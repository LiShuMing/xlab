// Package scheduler implements a GPU-aware, topology-aware, and gang-capable
// Kubernetes scheduler (analogue of kube-scheduler + Volcano/Kueue coscheduling
// + DRA GPU topology plugins).
//
// What it teaches:
//
//   - Filter + Score pipeline: every scheduling decision first filters nodes
//     that cannot satisfy GPU count / VRAM / readiness, then scores feasible
//     nodes using pluggable policies (BinPack to minimize whole-GPU cluster
//     fragmentation vs Spread for fault isolation) plus NVLink island affinity.
//   - Topology-aware device selection: when a Pod requests >= 2 GPUs (e.g.
//     Tensor Parallelism), placing all GPUs inside one NVLinkGroup avoids slow
//     PCIe fallback and receives a strong score bonus.
//   - Gang Scheduling (Coscheduling): multi-Pod distributed training or TP/PP
//     jobs sharing a PodGroup must bind all MinAvailable Pods atomically or
//     bind none. Without atomic reservation, interleaved arrivals of two large
//     jobs deadlock permanently (each holds half the cluster waiting for more).
//   - Single write path: bindings are committed solely via apiserver.Server
//     using optimistic concurrency (resourceVersion), preserving k8s-lab's
//     control-plane architecture.
//
// Simplifications vs real kube-scheduler:
//   - No preemption/eviction of lower-priority running Pods.
//   - Single-process cluster snapshot rebuilt from apiserver/informer per cycle.
//   - GPU allocation is exclusive per physical GPU ID (no MIG/MPS slicing here).
package scheduler

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"slices"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apiserver"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/informer"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/workqueue"
)

// ScorePolicy controls how feasible nodes are ranked when placing GPU Pods.
type ScorePolicy string

const (
	// PolicyBinPack prefers fuller nodes (least remaining free GPUs) so whole
	// empty nodes stay intact for large multi-GPU jobs (low fragmentation).
	PolicyBinPack ScorePolicy = "binpack"
	// PolicySpread prefers emptier nodes (most remaining free GPUs) to balance
	// load across the cluster, at the cost of higher multi-GPU fragmentation.
	PolicySpread ScorePolicy = "spread"
)

// Option configures a Scheduler.
type Option func(*Scheduler)

// WithScorePolicy selects BinPack (default) or Spread scoring.
func WithScorePolicy(p ScorePolicy) Option {
	return func(s *Scheduler) { s.policy = p }
}

// WithLogger attaches a logger; nil discards output.
func WithLogger(l *log.Logger) Option {
	return func(s *Scheduler) { s.logger = l }
}

// Scheduler binds unscheduled Pods (Spec.NodeName == "") to ready Nodes.
type Scheduler struct {
	api    *apiserver.Server
	pods   *informer.Informer
	nodes  *informer.Informer
	queue  *workqueue.Queue
	policy ScorePolicy
	logger *log.Logger

	// mu serializes ScheduleOnce so concurrent callers or worker goroutines
	// cannot double-book the same physical GPU ID within one cycle.
	mu sync.Mutex
}

// New constructs a Scheduler wired to Pod and Node informers.
// Either informer may be nil when driving ScheduleOnce directly in unit tests.
func New(api *apiserver.Server, podInf, nodeInf *informer.Informer, opts ...Option) *Scheduler {
	s := &Scheduler{
		api:    api,
		pods:   podInf,
		nodes:  nodeInf,
		queue:  workqueue.New(),
		policy: PolicyBinPack,
		logger: log.New(io.Discard, "", 0),
	}
	for _, opt := range opts {
		opt(s)
	}
	if s.logger == nil {
		s.logger = log.New(io.Discard, "", 0)
	}

	enqueueObj := func(key string, obj apis.Object) {
		s.queue.Add(eventNamespace(key, obj))
	}
	enqueueUpdate := func(key string, oldObj, newObj apis.Object) {
		newNS := eventNamespace(key, newObj)
		s.queue.Add(newNS)
		if oldObj != nil {
			if oldNS := eventNamespace(key, oldObj); oldNS != newNS {
				s.queue.Add(oldNS)
			}
		}
	}
	if podInf != nil {
		podInf.AddHandler(informer.HandlerFuncs{
			AddFunc:    enqueueObj,
			UpdateFunc: enqueueUpdate,
			DeleteFunc: enqueueObj,
		})
	}
	if nodeInf != nil {
		nodeInf.AddHandler(informer.HandlerFuncs{
			AddFunc:    enqueueObj,
			UpdateFunc: enqueueUpdate,
			DeleteFunc: enqueueObj,
		})
	}
	return s
}

func eventNamespace(key string, obj apis.Object) string {
	if obj != nil {
		if meta := obj.GetObjectMeta(); meta != nil && meta.Namespace != "" {
			return meta.Namespace
		}
	}
	if ns, _, ok := strings.Cut(key, "/"); ok && ns != "" {
		return ns
	}
	return "default"
}

// Run processes per-namespace scheduling triggers until ctx is cancelled.
func (s *Scheduler) Run(ctx context.Context) {
	if s.pods != nil && !s.pods.WaitForSync(ctx) {
		s.queue.ShutDown()
		return
	}
	if s.nodes != nil && !s.nodes.WaitForSync(ctx) {
		s.queue.ShutDown()
		return
	}
	var wg sync.WaitGroup
	wg.Go(func() { s.worker(ctx) })
	<-ctx.Done()
	s.queue.ShutDown()
	wg.Wait()
}

func (s *Scheduler) worker(ctx context.Context) {
	for {
		ns, shutdown := s.queue.Get()
		if shutdown {
			return
		}
		_, err := s.ScheduleOnce(ctx, ns)
		s.queue.Done(ns)
		if err != nil && !errors.Is(err, context.Canceled) {
			s.logger.Printf("scheduler cycle (%s) error: %v", ns, err)
			if ctx.Err() == nil {
				s.queue.Add(ns)
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(25 * time.Millisecond):
			}
		}
	}
}

type nodeState struct {
	node     *apis.Node
	freeGPUs map[int]apis.GPUDevice
}

type placement struct {
	pod      *apis.Pod
	nodeName string
	gpuIDs   []int
}

// ScheduleOnce runs a deterministic scheduling pass over all unscheduled Pods
// in `namespace` and commits bindings through apiserver.Server. Returns the
// number of Pods newly bound during this pass.
func (s *Scheduler) ScheduleOnce(ctx context.Context, namespace string) (int, error) {
	if ctx.Err() != nil {
		return 0, ctx.Err()
	}
	s.mu.Lock()
	defer s.mu.Unlock()

	snap, _, err := s.api.ListSnapshot(namespace, "nodes", "pods")
	if err != nil {
		return 0, err
	}
	nodeObjs := snap["nodes"]
	podObjs := snap["pods"]

	cluster := make(map[string]*nodeState, len(nodeObjs))
	for _, obj := range nodeObjs {
		n := obj.(*apis.Node)
		if !n.Status.Ready || n.Spec.Unschedulable {
			continue
		}
		free := make(map[int]apis.GPUDevice, len(n.Spec.GPUs))
		for _, g := range n.Spec.GPUs {
			free[g.ID] = g
		}
		cluster[n.Name] = &nodeState{node: n, freeGPUs: free}
	}

	var unscheduled []*apis.Pod
	boundByGroup := make(map[string]int)
	groupMin := make(map[string]int)
	groupInvalid := make(map[string]bool)

	recordGroupMin := func(p *apis.Pod) {
		if p.Spec.PodGroup == "" {
			return
		}
		if prev, seen := groupMin[p.Spec.PodGroup]; seen {
			if prev != p.Spec.MinAvailable {
				groupInvalid[p.Spec.PodGroup] = true
			}
		} else {
			groupMin[p.Spec.PodGroup] = p.Spec.MinAvailable
		}
	}

	for _, obj := range podObjs {
		p := obj.(*apis.Pod)
		if p.Status.Phase == apis.PodSucceeded || p.Status.Phase == apis.PodFailed {
			continue
		}
		recordGroupMin(p)
		if p.Spec.NodeName != "" {
			if p.Spec.PodGroup != "" {
				boundByGroup[p.Spec.PodGroup]++
			}
			if ns, ok := cluster[p.Spec.NodeName]; ok {
				for _, gid := range p.Spec.AssignedGPUs {
					delete(ns.freeGPUs, gid)
				}
			}
			continue
		}
		unscheduled = append(unscheduled, p)
	}

	sort.Slice(unscheduled, func(i, j int) bool {
		ti, tj := unscheduled[i].CreationTimestamp, unscheduled[j].CreationTimestamp
		if !ti.Equal(tj) {
			return ti.Before(tj)
		}
		return unscheduled[i].Name < unscheduled[j].Name
	})

	type schedUnit struct {
		groupName    string
		minAvailable int
		pods         []*apis.Pod
	}
	var units []*schedUnit
	groupIdx := make(map[string]int)
	for _, p := range unscheduled {
		if p.Spec.PodGroup == "" {
			units = append(units, &schedUnit{minAvailable: 1, pods: []*apis.Pod{p}})
			continue
		}
		if groupInvalid[p.Spec.PodGroup] {
			continue
		}
		minAvail := max(1, groupMin[p.Spec.PodGroup])
		if idx, ok := groupIdx[p.Spec.PodGroup]; ok {
			units[idx].pods = append(units[idx].pods, p)
		} else {
			groupIdx[p.Spec.PodGroup] = len(units)
			units = append(units, &schedUnit{
				groupName:    p.Spec.PodGroup,
				minAvailable: minAvail,
				pods:         []*apis.Pod{p},
			})
		}
	}
	for grp := range groupInvalid {
		s.logger.Printf("scheduler: skipping podGroup %q in %s due to inconsistent minAvailable across members", grp, namespace)
	}

	var unitCommits [][]placement
	for _, u := range units {
		if u.groupName == "" || u.minAvailable <= 1 {
			for _, p := range u.pods {
				if planned, ok := s.planUnitAtomic(cluster, []*apis.Pod{p}); ok {
					unitCommits = append(unitCommits, planned)
				}
			}
			continue
		}
		alreadyBound := boundByGroup[u.groupName]
		if alreadyBound+len(u.pods) < u.minAvailable {
			continue
		}
		rest := u.pods
		if alreadyBound < u.minAvailable {
			needed := u.minAvailable - alreadyBound
			planned, ok := s.planUnitAtomic(cluster, u.pods[:needed])
			if !ok {
				continue
			}
			unitCommits = append(unitCommits, planned)
			rest = u.pods[needed:]
		}
		// Once the gang's MinAvailable quorum is admitted, allow additional
		// members beyond MinAvailable to bind individually as GPUs permit.
		for _, extra := range rest {
			if planned, ok := s.planUnitAtomic(cluster, []*apis.Pod{extra}); ok {
				unitCommits = append(unitCommits, planned)
			}
		}
	}

	bound := 0
	for _, unit := range unitCommits {
		if ctx.Err() != nil {
			return bound, ctx.Err()
		}
		items := make([]apiserver.BatchUpdateItem, len(unit))
		for i, pl := range unit {
			updated := pl.pod.DeepCopyObject().(*apis.Pod)
			updated.Spec.NodeName = pl.nodeName
			updated.Spec.AssignedGPUs = append([]int(nil), pl.gpuIDs...)
			rv, _ := strconv.ParseUint(pl.pod.ResourceVersion, 10, 64)
			origUID := pl.pod.UID
			items[i] = apiserver.BatchUpdateItem{
				Obj:                     updated,
				ExpectedResourceVersion: rv,
				Check: func(cur apis.Object) error {
					curPod, ok := cur.(*apis.Pod)
					if !ok {
						return fmt.Errorf("scheduler: stored object is %T, want *apis.Pod", cur)
					}
					if origUID != "" && curPod.UID != origUID {
						return fmt.Errorf("%w: pod %s recreated", apiserver.ErrConflict, curPod.Name)
					}
					if curPod.Spec.NodeName != "" {
						return fmt.Errorf("%w: pod %s already bound to %s", apiserver.ErrConflict, curPod.Name, curPod.Spec.NodeName)
					}
					if curPod.Status.Phase == apis.PodSucceeded || curPod.Status.Phase == apis.PodFailed {
						return fmt.Errorf("%w: pod %s is terminal (%s)", apiserver.ErrConflict, curPod.Name, curPod.Status.Phase)
					}
					return nil
				},
			}
		}
		if _, err := s.api.UpdateBatch("pods", items); err != nil {
			return bound, err
		}
		bound += len(unit)
	}
	return bound, nil
}

func (s *Scheduler) planUnitAtomic(cluster map[string]*nodeState, pods []*apis.Pod) ([]placement, bool) {
	// Plan most-constrained Pods first (more GPUs, then higher VRAM) so a
	// smaller request never greedily claims the only large-VRAM GPU needed by
	// a sibling in the same gang, while preserving original order in the result.
	order := make([]int, len(pods))
	for i := range order {
		order[i] = i
	}
	sort.SliceStable(order, func(a, b int) bool {
		pa, pb := pods[order[a]], pods[order[b]]
		if pa.Spec.GPURequest != pb.Spec.GPURequest {
			return pa.Spec.GPURequest > pb.Spec.GPURequest
		}
		if pa.Spec.GPUMemoryMiB != pb.Spec.GPUMemoryMiB {
			return pa.Spec.GPUMemoryMiB > pb.Spec.GPUMemoryMiB
		}
		return order[a] < order[b]
	})

	if planned, ok := s.planUnitGreedy(cluster, pods, order); ok {
		return planned, true
	}
	if len(pods) <= 1 {
		return nil, false
	}
	// Fallback bounded backtracking for heterogeneous multi-node/GPU gangs.
	out := make([]placement, len(pods))
	budget := 256
	if s.planUnitBacktrack(cluster, pods, order, 0, out, &budget) {
		return out, true
	}
	return nil, false
}

func (s *Scheduler) planUnitGreedy(cluster map[string]*nodeState, pods []*apis.Pod, order []int) ([]placement, bool) {
	planned := make([]placement, len(pods))
	type reserved struct {
		nodeName string
		devs     []apis.GPUDevice
	}
	var undo []reserved

	for _, origIdx := range order {
		p := pods[origIdx]
		nodeName, devs, ok := s.selectNodeAndGPUs(cluster, p)
		if !ok {
			for i := len(undo) - 1; i >= 0; i-- {
				ns := cluster[undo[i].nodeName]
				for _, d := range undo[i].devs {
					ns.freeGPUs[d.ID] = d
				}
			}
			return nil, false
		}
		ns := cluster[nodeName]
		gpuIDs := make([]int, 0, len(devs))
		for _, d := range devs {
			delete(ns.freeGPUs, d.ID)
			gpuIDs = append(gpuIDs, d.ID)
		}
		sort.Ints(gpuIDs)
		undo = append(undo, reserved{nodeName: nodeName, devs: devs})
		planned[origIdx] = placement{pod: p, nodeName: nodeName, gpuIDs: gpuIDs}
	}
	return planned, true
}

func (s *Scheduler) planUnitBacktrack(cluster map[string]*nodeState, pods []*apis.Pod, order []int, depth int, out []placement, budget *int) bool {
	if depth == len(order) {
		return true
	}
	if *budget <= 0 {
		return false
	}
	*budget--

	origIdx := order[depth]
	p := pods[origIdx]
	candidates := s.rankedNodeCandidates(cluster, p)
	for _, cand := range candidates {
		ns := cluster[cand.nodeName]
		gpuIDs := make([]int, 0, len(cand.devs))
		for _, d := range cand.devs {
			delete(ns.freeGPUs, d.ID)
			gpuIDs = append(gpuIDs, d.ID)
		}
		sort.Ints(gpuIDs)
		out[origIdx] = placement{pod: p, nodeName: cand.nodeName, gpuIDs: gpuIDs}

		if s.planUnitBacktrack(cluster, pods, order, depth+1, out, budget) {
			return true
		}
		for _, d := range cand.devs {
			ns.freeGPUs[d.ID] = d
		}
	}
	return false
}

type nodeCandidate struct {
	nodeName string
	devs     []apis.GPUDevice
	score    int
}

func (s *Scheduler) rankedNodeCandidates(cluster map[string]*nodeState, pod *apis.Pod) []nodeCandidate {
	reqGPUs := pod.Spec.GPURequest
	reqMem := pod.Spec.GPUMemoryMiB

	nodeNames := make([]string, 0, len(cluster))
	for name := range cluster {
		nodeNames = append(nodeNames, name)
	}
	sort.Strings(nodeNames)

	var cands []nodeCandidate
	for _, name := range nodeNames {
		ns := cluster[name]
		if reqGPUs == 0 {
			score := 100
			if s.policy == PolicySpread {
				score += len(ns.freeGPUs)
			}
			cands = append(cands, nodeCandidate{nodeName: name, score: score})
			continue
		}

		var eligible []apis.GPUDevice
		for _, d := range ns.freeGPUs {
			if d.MemoryMiB >= reqMem {
				eligible = append(eligible, d)
			}
		}
		if len(eligible) < reqGPUs {
			continue
		}
		chosen, sameNVLink := pickBestGPUs(eligible, reqGPUs)
		remainingFree := len(ns.freeGPUs) - reqGPUs
		totalGPUs := max(1, len(ns.node.Spec.GPUs))

		var score int
		if s.policy == PolicyBinPack {
			score = 100 - (remainingFree*100)/totalGPUs
		} else {
			score = (remainingFree * 100) / totalGPUs
		}
		if reqGPUs >= 2 && sameNVLink {
			score += 200
		}
		cands = append(cands, nodeCandidate{nodeName: name, devs: chosen, score: score})
	}
	sort.SliceStable(cands, func(i, j int) bool {
		if cands[i].score != cands[j].score {
			return cands[i].score > cands[j].score
		}
		return cands[i].nodeName < cands[j].nodeName
	})
	return cands
}

func (s *Scheduler) selectNodeAndGPUs(cluster map[string]*nodeState, pod *apis.Pod) (string, []apis.GPUDevice, bool) {
	cands := s.rankedNodeCandidates(cluster, pod)
	if len(cands) == 0 {
		return "", nil, false
	}
	return cands[0].nodeName, cands[0].devs, true
}

func pickBestGPUs(eligible []apis.GPUDevice, k int) ([]apis.GPUDevice, bool) {
	// Best-fit VRAM ordering (smallest sufficient MemoryMiB first, then ID
	// ascending) preserves high-VRAM GPUs for Pods that actually require them.
	lessDevice := func(a, b apis.GPUDevice) bool {
		if a.MemoryMiB != b.MemoryMiB {
			return a.MemoryMiB < b.MemoryMiB
		}
		return a.ID < b.ID
	}

	byGroup := make(map[string][]apis.GPUDevice)
	for _, d := range eligible {
		byGroup[d.NVLinkGroup] = append(byGroup[d.NVLinkGroup], d)
	}

	groupKeys := make([]string, 0, len(byGroup))
	for g := range byGroup {
		groupKeys = append(groupKeys, g)
	}
	sort.Strings(groupKeys)

	var bestIsland []apis.GPUDevice
	for _, g := range groupKeys {
		devs := byGroup[g]
		if g == "" || len(devs) < k {
			continue
		}
		sort.Slice(devs, func(i, j int) bool { return lessDevice(devs[i], devs[j]) })
		if bestIsland == nil || len(devs) < len(bestIsland) {
			bestIsland = devs
		}
	}
	if bestIsland != nil {
		return append([]apis.GPUDevice(nil), bestIsland[:k]...), true
	}

	sorted := append([]apis.GPUDevice(nil), eligible...)
	sort.Slice(sorted, func(i, j int) bool { return lessDevice(sorted[i], sorted[j]) })
	return sorted[:k], false
}

// ClusterMetrics summarizes fragmentation and GPU utilization for evaluation.
type ClusterMetrics struct {
	TotalGPUs             int
	AllocatedGPUs         int
	FreeGPUs              int
	MaxContiguousNodeFree int
	FragmentationRatio    float64
}

// ComputeClusterMetrics calculates utilization and fragmentation for a target large job size.
func ComputeClusterMetrics(api *apiserver.Server, namespace string, targetJobGPUs int) (ClusterMetrics, error) {
	snap, _, err := api.ListSnapshot(namespace, "nodes", "pods")
	if err != nil {
		return ClusterMetrics{}, err
	}
	nodeObjs := snap["nodes"]
	podObjs := snap["pods"]

	usedByNode := make(map[string]map[int]struct{})
	for _, obj := range podObjs {
		p := obj.(*apis.Pod)
		if p.Spec.NodeName == "" || p.Status.Phase == apis.PodSucceeded || p.Status.Phase == apis.PodFailed {
			continue
		}
		if usedByNode[p.Spec.NodeName] == nil {
			usedByNode[p.Spec.NodeName] = make(map[int]struct{})
		}
		for _, gid := range p.Spec.AssignedGPUs {
			usedByNode[p.Spec.NodeName][gid] = struct{}{}
		}
	}

	var m ClusterMetrics
	strandedFree := 0
	for _, obj := range nodeObjs {
		n := obj.(*apis.Node)
		total := len(n.Spec.GPUs)
		used := len(usedByNode[n.Name])
		free := total - used
		m.TotalGPUs += total
		m.AllocatedGPUs += used
		m.FreeGPUs += free
		if free > m.MaxContiguousNodeFree {
			m.MaxContiguousNodeFree = free
		}
		if free > 0 && free < targetJobGPUs {
			strandedFree += free
		}
	}
	if m.FreeGPUs > 0 {
		m.FragmentationRatio = float64(strandedFree) / float64(m.FreeGPUs)
	}
	return m, nil
}

// VerifyClusterInvariants checks strict GPU conservation across an atomic
// single-revision cluster snapshot of nodes and pods.
func VerifyClusterInvariants(api *apiserver.Server, namespace string) error {
	snap, _, err := api.ListSnapshot(namespace, "nodes", "pods")
	if err != nil {
		return err
	}
	nodeObjs := snap["nodes"]
	podObjs := snap["pods"]

	nodeGPUs := make(map[string]map[int]apis.GPUDevice, len(nodeObjs))
	for _, obj := range nodeObjs {
		n := obj.(*apis.Node)
		m := make(map[int]apis.GPUDevice, len(n.Spec.GPUs))
		for _, g := range n.Spec.GPUs {
			m[g.ID] = g
		}
		nodeGPUs[n.Name] = m
	}

	type gpuKey struct {
		node string
		id   int
	}
	owner := make(map[gpuKey]string)

	for _, obj := range podObjs {
		p := obj.(*apis.Pod)
		if p.Spec.NodeName == "" || p.Status.Phase == apis.PodSucceeded || p.Status.Phase == apis.PodFailed {
			continue
		}
		devs, ok := nodeGPUs[p.Spec.NodeName]
		if !ok {
			return fmt.Errorf("pod %s bound to unknown node %q", p.Name, p.Spec.NodeName)
		}
		if len(p.Spec.AssignedGPUs) != p.Spec.GPURequest {
			return fmt.Errorf("pod %s requested %d GPUs but assigned %v", p.Name, p.Spec.GPURequest, p.Spec.AssignedGPUs)
		}
		seenLocal := make([]int, 0, len(p.Spec.AssignedGPUs))
		for _, gid := range p.Spec.AssignedGPUs {
			if slices.Contains(seenLocal, gid) {
				return fmt.Errorf("pod %s has duplicate GPU ID %d", p.Name, gid)
			}
			seenLocal = append(seenLocal, gid)
			dev, exists := devs[gid]
			if !exists {
				return fmt.Errorf("pod %s assigned non-existent GPU %d on node %s", p.Name, gid, p.Spec.NodeName)
			}
			if dev.MemoryMiB < p.Spec.GPUMemoryMiB {
				return fmt.Errorf("pod %s needs %d MiB VRAM, got GPU %d with %d MiB", p.Name, p.Spec.GPUMemoryMiB, gid, dev.MemoryMiB)
			}
			gk := gpuKey{node: p.Spec.NodeName, id: gid}
			if prev, conflict := owner[gk]; conflict {
				return fmt.Errorf("GPU %s/%d double-booked by pods %s and %s", p.Spec.NodeName, gid, prev, p.Name)
			}
			owner[gk] = p.Name
		}
	}
	return nil
}
