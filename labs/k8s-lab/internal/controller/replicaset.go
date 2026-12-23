// Package controller implements the reconciliation loops of the mini control
// plane — the lab's version of kube-controller-manager.
//
// What it teaches about Kubernetes controllers:
//
//   - A controller is an infinite loop with one job: make observed state
//     match desired state. It never trusts its memory of what happened; each
//     pass re-reads the world (level-triggered). A missed event delays
//     convergence by one requeue — it can never corrupt it.
//   - Events are just doorbells. The informer enqueues KEYS; the worker pulls
//     a key and reconciles from the cache + apiserver. This indirection gives
//     deduplication (the workqueue), failure isolation (one bad object cannot
//     stall the loop) and safe requeue-on-conflict.
//   - Ownership is expressed through labels. The ReplicaSet "owns" Pods by
//     selecting them, not by holding pointers — the same mechanism real
//     Kubernetes uses (via ownerReferences, which we fold into labels for
//     simplicity).
//   - Spec is read-only to the controller; Status is written through the
//     status subresource; children (Pods) are created/deleted through the
//     apiserver. Those three write paths are the entire surface a controller
//     touches.
package controller

import (
	"context"
	"errors"
	"fmt"
	"hash/fnv"
	"io"
	"log"
	"math"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apiserver"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/informer"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/metrics"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/workqueue"
)

// ReplicaSetController drives observed Pod counts toward spec.replicas for
// every ReplicaSet, mirroring kube-controller-manager's ReplicaSet controller.
type ReplicaSetController struct {
	api *apiserver.Server

	rsInformers []*informer.Informer // one per namespace we watch; lab uses one
	podInformer *informer.Informer   // Pods informer for sync gating & relist hooks
	podCache    *informer.Cache      // Pods informer's cache for adoption scans

	queue *workqueue.RateLimitingQueue

	logger  *log.Logger
	metrics *metrics.ControlPlaneMetrics

	// exp records, per ReplicaSet, how many Pod creations/deletions we have
	// issued but not yet seen come back through the informer. It is the
	// lab's ControllerExpectations and the key to not over-provisioning.
	exp *expectations

	// podSeq numbers generated Pod names. Guarded by mu because reconcile
	// runs on a single worker in the lab, but the controller should stay
	// correct if someone raises workers above 1.
	mu     sync.Mutex
	podSeq map[string]int // rsKey -> next ordinal
}

// expectations is a simplified k8s ControllerExpectations.
//
// Why it exists (the subtlest bug in naive controllers):
//
// A controller acts on its informer CACHE, which lags the apiserver by the
// watch-delivery latency. Suppose reconcile creates 3 Pods and returns. Those
// Pods are in the store, but the Pod Add events have not reached the cache
// yet. If anything re-enqueues the ReplicaSet in that window — and in a
// level-triggered system something always does — the next reconcile still
// counts 0 owned Pods and creates 3 MORE. Left unchecked this is an
// over-provisioning storm.
//
// The fix real Kubernetes uses: before acting, record "I expect N creations
// for this owner". Each observed Pod Add decrements the count. Reconcile
// refuses to create/delete again until expectations are SATISFIED (back to
// zero), which by definition means the cache has caught up with what we did.
// Only then is it safe to diff desired vs observed again.
type expEntry struct {
	cre      int
	del      int
	maxRV    uint64 // highest committed store RV for this batch
	inFlight bool   // true while reconcile is still executing the batch loop
}

type expectations struct {
	mu      sync.Mutex
	entries map[string]*expEntry
}

func newExpectations() *expectations {
	return &expectations{entries: make(map[string]*expEntry)}
}

// expectCreations records that n Pod creations are in flight for key.
func (e *expectations) expectCreations(key string, n int) {
	if n <= 0 {
		return
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	en := e.entries[key]
	if en == nil {
		en = &expEntry{}
		e.entries[key] = en
	}
	en.cre = n
	en.maxRV = 0
	en.inFlight = true
}

// expectDeletions records that n Pod deletions are in flight for key.
func (e *expectations) expectDeletions(key string, n int) {
	if n <= 0 {
		return
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	en := e.entries[key]
	if en == nil {
		en = &expEntry{}
		e.entries[key] = en
	}
	en.del = n
	en.maxRV = 0
	en.inFlight = true
}

// recordCommit updates the highest committed resourceVersion for key's active
// batch so a later relist at rv >= maxRV knows all committed operations are
// reflected in the new cache snapshot.
func (e *expectations) recordCommit(key string, rv uint64) {
	if rv == 0 {
		return
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	if en := e.entries[key]; en != nil && rv > en.maxRV {
		en.maxRV = rv
	}
}

// finishBatch marks the active create/delete loop complete and prunes the map
// entry if all expectations were already satisfied while the loop ran.
func (e *expectations) finishBatch(key string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	en := e.entries[key]
	if en == nil {
		return
	}
	en.inFlight = false
	if en.cre <= 0 && en.del <= 0 {
		delete(e.entries, key)
	}
}

// lowerCreations decrements pending creations by delta (floored at zero) and
// removes the map entry once satisfied and no batch is in flight.
func (e *expectations) lowerCreations(key string, delta int) {
	if delta <= 0 {
		return
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	en := e.entries[key]
	if en == nil {
		return
	}
	en.cre = max(0, en.cre-delta)
	if !en.inFlight && en.cre <= 0 && en.del <= 0 {
		delete(e.entries, key)
	}
}

// lowerDeletions decrements pending deletions by delta (floored at zero) and
// removes the map entry once satisfied and no batch is in flight.
func (e *expectations) lowerDeletions(key string, delta int) {
	if delta <= 0 {
		return
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	en := e.entries[key]
	if en == nil {
		return
	}
	en.del = max(0, en.del-delta)
	if !en.inFlight && en.cre <= 0 && en.del <= 0 {
		delete(e.entries, key)
	}
}

// creationObserved notes one Pod Add for key (floored at zero so a stray Add
// cannot drive the counter negative).
func (e *expectations) creationObserved(key string) {
	e.lowerCreations(key, 1)
}

// deletionObserved notes one Pod Delete for key (floored at zero).
func (e *expectations) deletionObserved(key string) {
	e.lowerDeletions(key, 1)
}

// satisfied reports whether all in-flight actions for key have been observed,
// i.e. the cache has caught up and it is safe to reconcile again.
func (e *expectations) satisfied(key string) bool {
	e.mu.Lock()
	defer e.mu.Unlock()
	en := e.entries[key]
	return en == nil || (en.cre <= 0 && en.del <= 0)
}

// delete drops any expectation state for a deleted ReplicaSet.
func (e *expectations) delete(key string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	delete(e.entries, key)
}

// clearCoveredByRelist clears expectations for every finished batch whose
// committed operations are all at or before the relisted snapshot revision rv,
// returning the affected keys so the controller re-enqueues them.
func (e *expectations) clearCoveredByRelist(rv uint64) []string {
	e.mu.Lock()
	defer e.mu.Unlock()
	var cleared []string
	for key, en := range e.entries {
		if !en.inFlight && en.maxRV > 0 && rv >= en.maxRV {
			delete(e.entries, key)
			cleared = append(cleared, key)
		}
	}
	sort.Strings(cleared)
	return cleared
}

// NewReplicaSetController wires a controller over an apiserver. The caller
// supplies (and separately runs) the informers so tests can inject fakes. A
// nil logger discards output. log.Logger is already safe for concurrent use,
// so no extra locking is needed around it.
func NewReplicaSetController(api *apiserver.Server, rsInformer, podInformer *informer.Informer, logger *log.Logger) *ReplicaSetController {
	if logger == nil {
		logger = log.New(io.Discard, "", 0)
	}
	c := &ReplicaSetController{
		api:         api,
		rsInformers: []*informer.Informer{rsInformer},
		podInformer: podInformer,
		podCache:    podInformer.Store(),
		queue: workqueue.NewRateLimitingQueue(
			workqueue.NewExponentialFailureRateLimiter(5*time.Millisecond, time.Second),
		),
		logger:  logger,
		metrics: metrics.NewControlPlaneMetrics(),
		exp:     newExpectations(),
		podSeq:  make(map[string]int),
	}

	enqueue := func(key string) {
		c.queue.Add(key)
		c.metrics.WorkqueueAdds.Inc()
		c.metrics.WorkqueueDepth.Set(int64(c.queue.Len()))
	}

	// The ONLY thing event handlers do is enqueue keys. Reading state here
	// would race with the worker; reconcile re-reads everything anyway.
	rsHandlers := informer.HandlerFuncs{
		AddFunc:    func(key string, _ apis.Object) { enqueue(key) },
		UpdateFunc: func(key string, _, _ apis.Object) { enqueue(key) },
		DeleteFunc: func(key string, _ apis.Object) {
			c.cleanupRS(key)
			enqueue(key)
		},
	}
	rsInformer.AddHandler(rsHandlers)

	// Pod events do two jobs: (1) decrement the owner's expectations so a
	// pending create/delete is marked observed, and (2) enqueue the OWNING
	// ReplicaSet — a Pod change only matters because it moves some RS away
	// from its desired count. This "map to owner" is client-go's
	// ownerReferences pattern, expressed through a label here.
	podHandlers := informer.HandlerFuncs{
		AddFunc: func(_ string, obj apis.Object) {
			if owner := obj.GetObjectMeta().Labels[OwnerLabel]; owner != "" {
				key := ownerKeyOf(obj)
				c.exp.creationObserved(key)
				enqueue(key)
			}
		},
		UpdateFunc: func(_ string, oldObj, newObj apis.Object) {
			newOwner := newObj.GetObjectMeta().Labels[OwnerLabel]
			if oldObj != nil {
				if oldOwner := oldObj.GetObjectMeta().Labels[OwnerLabel]; oldOwner != "" && oldOwner != newOwner {
					enqueue(ownerKeyOf(oldObj))
				}
			}
			if newOwner != "" {
				enqueue(ownerKeyOf(newObj))
			}
		},
		DeleteFunc: func(_ string, obj apis.Object) {
			if owner := obj.GetObjectMeta().Labels[OwnerLabel]; owner != "" {
				key := ownerKeyOf(obj)
				c.exp.deletionObserved(key)
				enqueue(key)
			}
		},
	}
	podInformer.AddHandler(podHandlers)
	podInformer.AddRelistHandler(func(rv uint64) {
		for _, key := range c.exp.clearCoveredByRelist(rv) {
			enqueue(key)
		}
	})

	return c
}

// cleanupRS releases per-ReplicaSet bookkeeping once an RS is deleted so
// churn across many distinct RS names never leaks heap memory.
func (c *ReplicaSetController) cleanupRS(key string) {
	c.exp.delete(key)
	c.mu.Lock()
	delete(c.podSeq, key)
	c.mu.Unlock()
}

// Metrics returns the controller's live telemetry counters and histograms.
func (c *ReplicaSetController) Metrics() *metrics.ControlPlaneMetrics {
	return c.metrics
}

// SetMetrics attaches an external shared ControlPlaneMetrics instance. Call
// before starting informers and Run(). Passing nil is ignored.
func (c *ReplicaSetController) SetMetrics(m *metrics.ControlPlaneMetrics) {
	if m != nil {
		c.metrics = m
	}
}

// OwnerLabel marks the ReplicaSet a Pod belongs to. Real Kubernetes uses
// metadata.ownerReferences plus the controller-uid label; a single label is
// enough for the lab and keeps the adoption logic readable.
//
// The value is the RS name only, so ownerKeyOf can build a cache key of the
// form "namespace/name". A slash in the label value would collide with that
// key format (splitKey parses at the first slash).
const OwnerLabel = "k8s-lab.owner"

// ownerKeyOf derives the cache key of the RS that owns a pod, from the label.
func ownerKeyOf(pod apis.Object) string {
	owner := pod.GetObjectMeta().Labels[OwnerLabel]
	return pod.GetObjectMeta().Namespace + "/" + owner
}

// Run blocks until ctx is cancelled, waiting for both ReplicaSet and Pod
// informer caches to complete their initial LIST before starting workers so
// the controller never reconciles against an empty unprimed Pod cache.
func (c *ReplicaSetController) Run(ctx context.Context, workers int) {
	if workers < 1 {
		workers = 1
	}
	for _, inf := range c.rsInformers {
		if inf != nil && !inf.WaitForSync(ctx) {
			c.queue.ShutDown()
			return
		}
	}
	if c.podInformer != nil && !c.podInformer.WaitForSync(ctx) {
		c.queue.ShutDown()
		return
	}
	var wg sync.WaitGroup
	for range workers {
		wg.Go(func() { c.worker(ctx) })
	}
	<-ctx.Done()
	c.queue.ShutDown()
	wg.Wait()
}

// worker is the reconcile pump: Get a key, reconcile, update backoff/forget,
// and only then release the key via Done so multi-worker retry accounting is
// serialized per key.
func (c *ReplicaSetController) worker(ctx context.Context) {
	for c.processNext(ctx) {
	}
}

func (c *ReplicaSetController) processNext(ctx context.Context) bool {
	key, shutdown := c.queue.Get()
	if shutdown {
		return false
	}
	defer func() {
		c.queue.Done(key)
		c.metrics.WorkqueueDepth.Set(int64(c.queue.Len()))
	}()

	start := time.Now()
	err := c.reconcile(ctx, key)
	c.metrics.ReconcileDuration.ObserveDuration(time.Since(start))
	if err != nil {
		if ctx.Err() != nil && errors.Is(err, context.Canceled) {
			return false
		}
		c.metrics.ReconcileErrors.Inc()
		if errors.Is(err, apiserver.ErrConflict) {
			c.metrics.ReconcileConflicts.Inc()
		}
		if errors.Is(err, apiserver.ErrInvalid) {
			// Deterministic validation error: spinning on the same spec cannot
			// succeed; drop backoff and wait for an RS update event.
			c.logger.Printf("reconcile %s rejected with invalid spec: %v (not requeuing)", key, err)
			c.queue.Forget(key)
			return true
		}
		// Per-key exponential backoff via RateLimitingQueue: failing keys
		// wait in the delaying heap without blocking this worker from
		// serving healthy keys.
		c.logger.Printf("reconcile %s failed: %v (rate-limited requeue)", key, err)
		if ctx.Err() == nil {
			c.queue.AddRateLimited(key)
			c.metrics.WorkqueueRequeues.Inc()
		}
	} else {
		c.metrics.ReconcileTotal.Inc()
		c.queue.Forget(key)
	}
	return true
}

// reconcile drives ONE ReplicaSet toward its desired replica count.
//
// The shape is deliberate and mirrors the real controller:
//
//  1. Read desired state (RS from informer cache; gone means deleted).
//  2. Read observed state (adopted Pods, scanned from the pod cache).
//  3. Diff and act through the apiserver only: create missing Pods, delete
//     surplus Pods.
//  4. Write Status back through the status subresource.
//
// Every step is idempotent: running reconcile twice with no external change
// is a no-op, which is what makes requeue-on-anything safe.
func (c *ReplicaSetController) reconcile(ctx context.Context, key string) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}

	ns, name, err := splitKey(key)
	if err != nil {
		return err
	}

	// 1. Desired state. The cache is the read path; the apiserver Get would
	// also work but costs a server round-trip — informers exist to avoid it.
	rsObj := c.rsInformers[0].Store().Get(key)
	if rsObj == nil {
		// The RS is gone; release its per-key bookkeeping so churn across many
		// RS names cannot retain stale expectations or pod sequence entries.
		c.cleanupRS(key)
		return nil
	}
	rs, ok := rsObj.(*apis.ReplicaSet)
	if !ok {
		return fmt.Errorf("controller: cached object for %s is %T, want *apis.ReplicaSet", key, rsObj)
	}

	// 2. Gate on expectations: if creates/deletes we issued have not been
	// observed back through the informer yet, the cache is stale and any
	// diff we compute now would double-count. Skip this pass; the Pod
	// Add/Delete events will requeue us once the cache catches up.
	if !c.exp.satisfied(key) {
		c.metrics.ReconcileSkippedExpectations.Inc()
		return nil
	}

	// 3. Observed state: all Pods in this namespace carrying our owner label.
	// Scanning the local cache is free; a real controller uses an indexed
	// informer — same idea, O(1) instead of O(n).
	owned := c.ownedPods(ns, name)

	// 4. Diff and act, recording expectations FIRST so a racing requeue
	// cannot re-diff before our actions are observed.
	desired := int(rs.Spec.Replicas)
	switch {
	case len(owned) < desired:
		n := desired - len(owned)
		c.exp.expectCreations(key, n)
		for i := range n {
			rv, err := c.createPod(ctx, ns, name, rs, owned)
			if err != nil {
				// Roll back this failed item AND all unattempted tail items so
				// expectations only retain already-committed creations.
				c.exp.lowerCreations(key, n-i)
				c.exp.finishBatch(key)
				return err
			}
			c.exp.recordCommit(key, rv)
		}
		c.exp.finishBatch(key)
	case len(owned) > desired:
		n := len(owned) - desired
		c.exp.expectDeletions(key, n)
		// Order newest-last (oldest survivors first) by CreationTimestamp, then
		// numeric ordinal suffix, then name — never lexicographic web-10 < web-9.
		sortPodsForScaleDown(owned)
		for k := range n {
			idx := len(owned) - 1 - k
			podName := owned[idx].GetObjectMeta().Name
			deleted, err := c.api.Delete("pods", ns, podName)
			if err != nil {
				// Roll back this failed delete AND all unattempted tail deletes.
				c.exp.lowerDeletions(key, n-k)
				c.exp.finishBatch(key)
				return err
			}
			c.exp.recordCommit(key, parseRV(deleted.GetObjectMeta().ResourceVersion))
			c.metrics.PodsDeleted.Inc()
			c.logger.Printf("rs %s: deleted surplus pod %s", key, podName)
		}
		c.exp.finishBatch(key)
	}

	// 5. Status — recomputed from the cache and written through the status
	// subresource so a concurrent spec write by the user cannot be clobbered.
	//
	// Critically, write ONLY when something changed. An unconditional write
	// bumps resourceVersion, which fires an RS Modified event, which requeues
	// the RS, which writes again... a self-sustaining busy loop that burns
	// revisions forever (and amplifies any cache-lag race into a pod storm).
	// "Do not write status you did not change" is a real controller rule for
	// exactly this reason.
	var ready int32
	for _, p := range owned {
		pod, ok := p.(*apis.Pod)
		if !ok {
			return fmt.Errorf("controller: cached pod for %s is %T, want *apis.Pod", key, p)
		}
		if pod.Status.Phase == apis.PodRunning {
			ready++
		}
	}
	ownedCount := clampInt32(len(owned))
	if rs.Status.Replicas == ownedCount && rs.Status.ReadyReplicas == ready {
		return nil // observed status already current; nothing to write
	}
	statusCopy, ok := rs.DeepCopyObject().(*apis.ReplicaSet)
	if !ok {
		return fmt.Errorf("controller: deep copy of %s is not *apis.ReplicaSet", key)
	}
	statusCopy.Status.Replicas = ownedCount
	statusCopy.Status.ReadyReplicas = ready
	cur, err := c.api.Get("replicasets", ns, name)
	if err != nil {
		return err
	}
	curRS, ok := cur.(*apis.ReplicaSet)
	if !ok {
		return fmt.Errorf("controller: apiserver object %s is %T, want *apis.ReplicaSet", key, cur)
	}
	if curRS.UID != rs.UID {
		// RS was recreated with the same name; let the new RS reconcile.
		return nil
	}
	if curRS.Status.Replicas == ownedCount && curRS.Status.ReadyReplicas == ready {
		// Server status already matches our computation (cache lagged); skip
		// redundant write to avoid extra watch notifications and RV conflicts.
		return nil
	}
	rv := parseRV(curRS.ResourceVersion)
	if _, err := c.api.UpdateStatus("replicasets", statusCopy, rv); err != nil {
		// A conflict here is fine: someone else moved the object. Requeue.
		return err
	}
	return nil
}

// ownedPods returns cache-sorted Pods in ns owned by the named RS.
func (c *ReplicaSetController) ownedPods(ns, rsName string) []apis.Object {
	var out []apis.Object
	for _, obj := range c.podCache.List() {
		meta := obj.GetObjectMeta()
		if meta.Namespace == ns && meta.Labels[OwnerLabel] == rsName {
			out = append(out, obj)
		}
	}
	return out
}

// createPod materialises spec.template into a real Pod through the apiserver.
// The generated name is <rs>-<ordinal> (or a hash-shortened DNS-1123 name when
// rsName is near the 253-byte limit), with the ordinal advancing per RS so
// retries after partial failure never collide. Returns the created Pod's
// resourceVersion for expectation relist tracking.
func (c *ReplicaSetController) createPod(ctx context.Context, ns, rsName string, rs *apis.ReplicaSet, owned []apis.Object) (uint64, error) {
	if ctx.Err() != nil {
		return 0, ctx.Err()
	}
	rsKey := ns + "/" + rsName
	c.mu.Lock()
	seq, ok := c.podSeq[rsKey]
	if !ok {
		seq = nextOrdinalFromOwned(owned)
	}
	c.podSeq[rsKey] = seq + 1
	c.mu.Unlock()

	tmpl := rs.Spec.Template.DeepCopy()
	labels := tmpl.Labels
	if labels == nil {
		labels = make(map[string]string)
	}
	labels[OwnerLabel] = rsName

	pod := &apis.Pod{
		ObjectMeta: apis.ObjectMeta{
			Name:      generatePodName(rsName, seq),
			Namespace: ns,
			Labels:    labels,
		},
		Spec: tmpl.Spec,
		// Status deliberately zero: the kubelet simulator owns it. A Pod is
		// born Pending in real Kubernetes too.
	}
	created, err := c.api.Create("pods", pod)
	if err != nil {
		return 0, fmt.Errorf("create pod %s: %w", pod.Name, err)
	}
	c.metrics.PodsCreated.Inc()
	c.logger.Printf("rs %s/%s: created pod %s", ns, rsName, pod.Name)
	return parseRV(created.GetObjectMeta().ResourceVersion), nil
}

const maxPodNameLen = 253

// generatePodName builds a DNS-1123 compliant Pod name within 253 bytes. Normal
// names keep the readable "<rsName>-<seq>" form; long names near 253 bytes are
// truncated with an 8-hex-char hash tag of the full rsName so distinct long
// ReplicaSets never collide.
func generatePodName(rsName string, seq int) string {
	suffix := fmt.Sprintf("-%d", seq)
	if len(rsName)+len(suffix) <= maxPodNameLen {
		return rsName + suffix
	}
	h := fnv.New32a()
	_, _ = h.Write([]byte(rsName))
	tag := fmt.Sprintf("-%08x%s", h.Sum32(), suffix)
	maxPrefix := maxPodNameLen - len(tag)
	prefix := rsName
	if len(prefix) > maxPrefix {
		prefix = prefix[:maxPrefix]
	}
	prefix = strings.TrimRight(prefix, "-.")
	if prefix == "" {
		prefix = "p"
	}
	return prefix + tag
}

// nextOrdinalFromOwned returns one past the largest trailing numeric ordinal
// among existing owned Pods so a recreated RS after cleanup never collides with
// surviving orphan Pods.
func nextOrdinalFromOwned(owned []apis.Object) int {
	next := 0
	for _, obj := range owned {
		if ord, ok := parseTrailingOrdinal(obj.GetObjectMeta().Name); ok && ord+1 > next {
			next = ord + 1
		}
	}
	return next
}

// parseTrailingOrdinal extracts the non-negative decimal integer after the
// final '-' in name (e.g. "web-10" -> 10, true).
func parseTrailingOrdinal(name string) (int, bool) {
	idx := strings.LastIndexByte(name, '-')
	if idx < 0 || idx+1 >= len(name) {
		return 0, false
	}
	n, err := strconv.Atoi(name[idx+1:])
	if err != nil || n < 0 {
		return 0, false
	}
	return n, true
}

// sortPodsForScaleDown orders owned Pods from oldest survivor (index 0) to
// newest victim (last index): CreationTimestamp ascending, then trailing
// numeric ordinal ascending, then name ascending.
func sortPodsForScaleDown(pods []apis.Object) {
	sort.Slice(pods, func(i, j int) bool {
		mi := pods[i].GetObjectMeta()
		mj := pods[j].GetObjectMeta()
		if !mi.CreationTimestamp.Equal(mj.CreationTimestamp) {
			return mi.CreationTimestamp.Before(mj.CreationTimestamp)
		}
		oi, oki := parseTrailingOrdinal(mi.Name)
		oj, okj := parseTrailingOrdinal(mj.Name)
		if oki && okj && oi != oj {
			return oi < oj
		}
		return mi.Name < mj.Name
	})
}

// splitKey parses "namespace/name" cache keys.
func splitKey(key string) (ns, name string, err error) {
	for i := range len(key) {
		if key[i] == '/' {
			return key[:i], key[i+1:], nil
		}
	}
	return "", "", fmt.Errorf("controller: malformed key %q, want namespace/name", key)
}

func clampInt32(n int) int32 {
	if n > math.MaxInt32 {
		return math.MaxInt32
	}
	if n < math.MinInt32 {
		return math.MinInt32
	}
	return int32(n)
}

// parseRV converts a resourceVersion string to uint64, treating garbage as 0
// (a blind write) rather than failing the reconcile.
func parseRV(s string) uint64 {
	var rv uint64
	for i := range len(s) {
		if s[i] < '0' || s[i] > '9' {
			return 0
		}
		rv = rv*10 + uint64(s[i]-'0')
	}
	return rv
}
