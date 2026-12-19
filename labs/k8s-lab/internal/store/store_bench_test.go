package store

import (
	"fmt"
	"strconv"
	"testing"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
)

func BenchmarkStoreCreateUpdateGet(b *testing.B) {
	st := New()
	defer st.Close()

	const key = "/pods/default/bench-0"
	pod := &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "bench-0", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx:1.25"},
	}
	if _, err := st.Create(key, pod); err != nil {
		b.Fatalf("Create: %v", err)
	}

	b.ResetTimer()
	for range b.N {
		got, err := st.Get(key)
		if err != nil {
			b.Fatalf("Get: %v", err)
		}
		p := got.(*apis.Pod)
		curRV, err := strconv.ParseUint(p.ResourceVersion, 10, 64)
		if err != nil {
			b.Fatalf("ParseUint: %v", err)
		}
		p.Spec.Image = "nginx:1.26"
		if _, err := st.Update(key, p, curRV); err != nil {
			b.Fatalf("Update: %v", err)
		}
	}
}

func BenchmarkStoreListWithPrefix(b *testing.B) {
	st := New()
	defer st.Close()

	for i := range 256 {
		name := fmt.Sprintf("pod-%03d", i)
		if _, err := st.Create("/pods/default/"+name, &apis.Pod{
			ObjectMeta: apis.ObjectMeta{Name: name, Namespace: "default"},
		}); err != nil {
			b.Fatalf("Create %s: %v", name, err)
		}
	}

	b.ResetTimer()
	for range b.N {
		items := st.List("/pods/default/")
		if len(items) != 256 {
			b.Fatalf("List len = %d, want 256", len(items))
		}
	}
}
