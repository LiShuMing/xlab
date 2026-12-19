package workqueue

import (
	"fmt"
	"testing"
)

func BenchmarkWorkqueueAddGetDone(b *testing.B) {
	q := New()
	defer q.ShutDown()

	keys := make([]string, 64)
	for i := range keys {
		keys[i] = fmt.Sprintf("default/rs-%02d", i)
	}

	b.ResetTimer()
	for i := range b.N {
		key := keys[i&63]
		q.Add(key)
		k, _ := q.Get()
		q.Done(k)
	}
}

func BenchmarkWorkqueueBurstDedup(b *testing.B) {
	q := New()
	defer q.ShutDown()

	keys := make([]string, 16)
	for i := range keys {
		keys[i] = fmt.Sprintf("default/hot-%02d", i)
	}

	b.ResetTimer()
	for range b.N {
		for j := range 64 {
			q.Add(keys[j&15])
		}
		for q.Len() > 0 {
			k, _ := q.Get()
			q.Done(k)
		}
	}
}
