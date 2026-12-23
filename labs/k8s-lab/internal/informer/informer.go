// Package informer implements the LIST+WATCH machinery behind client-go
// informers: a Reflector that mirrors one resource from the apiserver into a
// local, thread-safe cache and fires handler callbacks on every change.
//
// What it teaches about Kubernetes clients:
//
//   - Controllers do not poll the apiserver. On startup they LIST the whole
//     resource (seeding the cache and recording the list's resourceVersion),
//     then WATCH from that revision so no change is missed and none is seen
//     twice. This is why ListWithRevision pairs the snapshot with its
//     revision atomically.
//   - Reads hit the local cache, not the server: a controller reconciling in
//     a loop costs the apiserver nothing after the initial LIST. This is the
//     whole reason informers exist — a hundred controllers watching Pods
//     would otherwise melt the API server.
//   - Watches break (network, server restart, log compaction/etcd eviction).
//     The Reflector's response is always the same: relist. Correctness never
//     depends on seeing every event exactly once; it depends on the cache
//     eventually matching the server. Level-triggered design makes that safe.
//   - Handlers are notifications, not data. Our handlers just enqueue the
//     key; the reconcile reads state from the cache when it runs.
package informer

import (
	"context"
	"sort"
	"sync"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/store"
)

// terminationChecker is an optional extension implemented by ListWatch sources
// (such as ServerListWatch) that can report permanent termination (closed store
// or unknown resource) distinct from transient watch disconnects.
type terminationChecker interface {
	Terminated() bool
}

// ListWatch abstracts the two apiserver operations a Reflector needs,
// mirroring client-go's cache.ListerWatcher. Depending on this interface
// rather than a concrete server keeps the informer testable in isolation.
type ListWatch interface {
	// List returns a consistent snapshot with the revision it was taken at.
	List() ([]apis.Object, uint64)
	// Watch streams changes that occur after sinceRV. The returned func
	// cancels the watch; the channel closing means "relist needed".
	Watch(sinceRV uint64) (<-chan store.WatchEvent, func())
}

// ResourceEventHandler receives cache-change notifications, mirroring
// client-go's tool of the same name. Handlers run sequentially in the
// Reflector goroutine, so they must be cheap — enqueue a key, nothing more.
type ResourceEventHandler interface {
	OnAdd(key string, obj apis.Object)
	OnUpdate(key string, oldObj, newObj apis.Object)
	OnDelete(key string, obj apis.Object)
}

// HandlerFuncs adapts plain functions to ResourceEventHandler.
type HandlerFuncs struct {
	AddFunc    func(key string, obj apis.Object)
	UpdateFunc func(key string, oldObj, newObj apis.Object)
	DeleteFunc func(key string, obj apis.Object)
}

// OnAdd implements ResourceEventHandler.
func (h HandlerFuncs) OnAdd(key string, obj apis.Object) {
	if h.AddFunc != nil {
		h.AddFunc(key, obj)
	}
}

// OnUpdate implements ResourceEventHandler.
func (h HandlerFuncs) OnUpdate(key string, oldObj, newObj apis.Object) {
	if h.UpdateFunc != nil {
		h.UpdateFunc(key, oldObj, newObj)
	}
}

// OnDelete implements ResourceEventHandler.
func (h HandlerFuncs) OnDelete(key string, obj apis.Object) {
	if h.DeleteFunc != nil {
		h.DeleteFunc(key, obj)
	}
}

// Cache is the informer's local, thread-safe mirror of one resource. It is a
// cut-down client-go cache.Store / ThreadSafeStore.
type Cache struct {
	mu      sync.RWMutex
	objects map[string]apis.Object
}

// NewCache returns an empty Cache.
func NewCache() *Cache {
	return &Cache{objects: make(map[string]apis.Object)}
}

// Get returns the cached object for key (deep-copied, so callers cannot
// corrupt the cache) or nil if absent.
func (c *Cache) Get(key string) apis.Object {
	c.mu.RLock()
	defer c.mu.RUnlock()
	obj, ok := c.objects[key]
	if !ok {
		return nil
	}
	return obj.DeepCopyObject()
}

// List returns deep copies of every cached object, keyed-sorted for
// determinism.
func (c *Cache) List() []apis.Object {
	c.mu.RLock()
	defer c.mu.RUnlock()
	out := make([]apis.Object, 0, len(c.objects))
	keys := make([]string, 0, len(c.objects))
	for k := range c.objects {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		out = append(out, c.objects[k].DeepCopyObject())
	}
	return out
}

// Len returns the number of cached objects.
func (c *Cache) Len() int {
	c.mu.RLock()
	defer c.mu.RUnlock()
	return len(c.objects)
}

// replace swaps in a fresh snapshot and returns deep copies of any previously
// cached objects that disappeared in the new snapshot (sorted by key). Called
// by the Reflector after LIST so relist drops still surface Delete callbacks.
func (c *Cache) replace(objects []apis.Object) []apis.Object {
	c.mu.Lock()
	defer c.mu.Unlock()
	next := make(map[string]apis.Object, len(objects))
	for _, obj := range objects {
		next[keyOf(obj)] = copyObj(obj)
	}
	var removedKeys []string
	for k := range c.objects {
		if _, ok := next[k]; !ok {
			removedKeys = append(removedKeys, k)
		}
	}
	sort.Strings(removedKeys)
	removed := make([]apis.Object, 0, len(removedKeys))
	for _, k := range removedKeys {
		removed = append(removed, copyObj(c.objects[k]))
	}
	c.objects = next
	return removed
}

// upsert stores one object (Added/Modified event).
func (c *Cache) upsert(key string, obj apis.Object) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.objects[key] = copyObj(obj)
}

// remove deletes one object (Deleted event).
func (c *Cache) remove(key string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	delete(c.objects, key)
}

// Informer mirrors one resource from a ListWatch source into a Cache and
// dispatches events to registered handlers.
type Informer struct {
	lw    ListWatch
	cache *Cache

	hmu            sync.RWMutex // guards handlers, relistHandlers, and seeded
	handlers       []ResourceEventHandler
	relistHandlers []func(rv uint64)
	seeded         bool

	mu     sync.RWMutex
	lastRV uint64 // revision of the most recent applied state
	// hasSynced becomes true after the first LIST completes. Controllers
	// wait for it before reconciling, so they never act on a half-populated
	// cache — client-go's WaitForCacheSync exists for the same reason.
	hasSynced bool
	syncedCh  chan struct{}
	syncOnce  sync.Once
}

// New returns an Informer that mirrors via lw and notifies handlers.
func New(lw ListWatch, handlers ...ResourceEventHandler) *Informer {
	return &Informer{
		lw:       lw,
		cache:    NewCache(),
		handlers: handlers,
		syncedCh: make(chan struct{}),
	}
}

// Store exposes the read-only local cache.
func (in *Informer) Store() *Cache { return in.cache }

// HasSynced reports whether the initial LIST has completed at least once.
func (in *Informer) HasSynced() bool {
	in.mu.RLock()
	defer in.mu.RUnlock()
	return in.hasSynced
}

// LastResourceVersion returns the revision of the latest applied change.
func (in *Informer) LastResourceVersion() uint64 {
	in.mu.RLock()
	defer in.mu.RUnlock()
	return in.lastRV
}

// Run drives the Reflector until ctx is cancelled. It is the blocking entry
// point; callers typically run it in its own goroutine.
//
// The loop is intentionally simple and mirrors client-go's Reflector:
//
//	for { list-and-watch until the watch breaks; repeat }
//
// Every iteration is a fresh LIST followed by a WATCH from the list's
// revision, so watch breaks (channel close) cost one relist and no
// correctness — the defining trade-off of level-triggered systems.
func (in *Informer) Run(ctx context.Context) {
	const (
		initialBackoff = 2 * time.Millisecond
		maxBackoff     = 100 * time.Millisecond
	)
	var backoff time.Duration
	for {
		if ctx.Err() != nil || in.isTerminated() {
			return
		}
		delivered := in.listAndWatch(ctx)
		if ctx.Err() != nil || in.isTerminated() {
			return
		}
		if delivered {
			backoff = 0
			continue
		}
		// A single transient watch break (e.g. compaction gap or test-injected
		// disconnect) relists immediately; repeated consecutive empty closes
		// back off so a broken source cannot busy-spin the Reflector.
		if backoff == 0 {
			backoff = initialBackoff
			continue
		}
		timer := time.NewTimer(backoff)
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-timer.C:
		}
		backoff = min(backoff*2, maxBackoff)
	}
}

func (in *Informer) isTerminated() bool {
	if tc, ok := in.lw.(terminationChecker); ok {
		return tc.Terminated()
	}
	return false
}

// listAndWatch performs one LIST+WATCH cycle. It returns true when at least
// one watch event was received before the watch closed (indicating a healthy
// stream rather than an immediate close loop).
func (in *Informer) listAndWatch(ctx context.Context) bool {
	// LIST: atomically get a consistent snapshot and its revision.
	objs, rv := in.lw.List()
	removed := in.cache.replace(objs)
	in.mu.Lock()
	in.lastRV = rv
	in.hasSynced = true
	in.mu.Unlock()
	in.syncOnce.Do(func() { close(in.syncedCh) })

	// Capture the handler slice and mark seeded under hmu so any handler added
	// concurrently either joins this initial delivery or sees seeded=true and
	// replays the already-replaced cache in AddHandler.
	in.hmu.Lock()
	in.seeded = true
	handlers := make([]ResourceEventHandler, len(in.handlers))
	copy(handlers, in.handlers)
	relistHooks := make([]func(uint64), len(in.relistHandlers))
	copy(relistHooks, in.relistHandlers)
	in.hmu.Unlock()

	// Deliver Deletes for objects that vanished between the previous cache and
	// this relist snapshot so controllers re-enqueue affected owners.
	for _, oldObj := range removed {
		key := keyOf(oldObj)
		for _, h := range handlers {
			h.OnDelete(key, copyObj(oldObj))
		}
	}

	// Fire OnAdd for the seeded objects so controllers that enqueue on
	// add reconcile the world as it already exists at startup. client-go
	// does the same: initial list items are delivered as Adds.
	for _, obj := range objs {
		key := keyOf(obj)
		for _, h := range handlers {
			h.OnAdd(key, copyObj(obj))
		}
	}

	// Notify relist hooks with the authoritative snapshot revision so
	// controllers can retire expectations for short-lived objects already
	// reflected in this snapshot.
	for _, fn := range relistHooks {
		fn(rv)
	}

	if ctx.Err() != nil || in.isTerminated() {
		return false
	}

	// WATCH from the list revision: every later change arrives exactly once
	// until the channel closes.
	ch, stop := in.lw.Watch(rv)
	defer stop()

	delivered := false
	for {
		select {
		case <-ctx.Done():
			return delivered
		case ev, ok := <-ch:
			if !ok {
				// Watch broke: relist. This is normal, not an error —
				// compaction and server restarts do it in real clusters.
				return delivered
			}
			delivered = true
			in.applyEvent(ev)
		}
	}
}

// applyEvent updates the cache and notifies handlers for one watch event.
//
// Note the key normalization: the store's event key is its full path
// (/pods/default/web-0), but the cache — like client-go's — is keyed by
// namespace/name (MetaNamespaceKeyFunc). Deriving the key from the object's
// metadata keeps the LIST-seeded and WATCH-applied entries in one key space.
func (in *Informer) applyEvent(ev store.WatchEvent) {
	key := keyOf(ev.Object)
	switch ev.Type {
	case store.Added:
		in.cache.upsert(key, ev.Object)
		in.dispatchAdd(key, ev.Object)
	case store.Modified:
		old := in.cache.Get(key) // may be nil if we somehow missed the Add
		in.cache.upsert(key, ev.Object)
		in.dispatchUpdate(key, old, ev.Object)
	case store.Deleted:
		in.cache.remove(key)
		in.dispatchDelete(key, ev.Object)
	}

	in.mu.Lock()
	if ev.ResourceVersion > in.lastRV {
		in.lastRV = ev.ResourceVersion
	}
	in.mu.Unlock()
}

// AddHandler registers an extra handler after construction, mirroring
// client-go's SharedInformer.AddEventHandler. If the informer has already
// completed its initial LIST, the new handler is immediately seeded with
// deep-copied OnAdd notifications for all currently cached objects (outside
// the lock so callbacks remain re-entrant). Safe to call concurrently with Run.
func (in *Informer) AddHandler(h ResourceEventHandler) {
	in.hmu.Lock()
	in.handlers = append(in.handlers, h)
	var seed []apis.Object
	if in.seeded {
		// Lock order is strictly hmu -> cache.mu (Cache never calls Informer).
		seed = in.cache.List()
	}
	in.hmu.Unlock()

	for _, obj := range seed {
		h.OnAdd(keyOf(obj), obj)
	}
}

// AddRelistHandler registers a callback invoked after every LIST/relist cache
// replacement completes, passing the snapshot's authoritative resourceVersion.
func (in *Informer) AddRelistHandler(fn func(rv uint64)) {
	if fn == nil {
		return
	}
	in.hmu.Lock()
	in.relistHandlers = append(in.relistHandlers, fn)
	in.hmu.Unlock()
}

func (in *Informer) dispatchAdd(key string, obj apis.Object) {
	for _, h := range in.snapshotHandlers() {
		h.OnAdd(key, copyObj(obj))
	}
}

func (in *Informer) dispatchUpdate(key string, oldObj, newObj apis.Object) {
	for _, h := range in.snapshotHandlers() {
		h.OnUpdate(key, copyObj(oldObj), copyObj(newObj))
	}
}

func (in *Informer) dispatchDelete(key string, obj apis.Object) {
	for _, h := range in.snapshotHandlers() {
		h.OnDelete(key, copyObj(obj))
	}
}

func copyObj(obj apis.Object) apis.Object {
	if obj == nil {
		return nil
	}
	return obj.DeepCopyObject()
}

// snapshotHandlers copies the handler slice so dispatch never holds the lock
// while calling user code (which may call AddHandler and deadlock otherwise).
func (in *Informer) snapshotHandlers() []ResourceEventHandler {
	in.hmu.RLock()
	defer in.hmu.RUnlock()
	out := make([]ResourceEventHandler, len(in.handlers))
	copy(out, in.handlers)
	return out
}

// WaitForSync blocks until the informer has completed its first LIST or ctx
// is cancelled, reporting which happened. It is the lab's version of
// cache.WaitForCacheSync.
func (in *Informer) WaitForSync(ctx context.Context) bool {
	if in.HasSynced() {
		return true
	}
	select {
	case <-in.syncedCh:
		return true
	case <-ctx.Done():
		return false
	}
}

// keyOf derives the cache key from an object's metadata. The store already
// uses apis.Key paths as event keys; rebuilding from metadata keeps the cache
// self-consistent even if an event's Key and object ever disagreed.
func keyOf(obj apis.Object) string {
	meta := obj.GetObjectMeta()
	if meta == nil {
		return ""
	}
	return meta.Namespace + "/" + meta.Name
}
