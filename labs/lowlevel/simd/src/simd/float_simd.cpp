// Single-binary SIMD particle-force benchmark: Scalar AoS vs Scalar SoA vs SSE vs AVX2+FMA vs AVX-512F.
//
// Fixes three historical issues in the original scratchpad:
//   1. Non-zero deterministic particle/center initialization + epsilon softening (eliminates 0.0/0.0 NaN).
//   2. Mandatory numerical equivalence verification against scalar AoS before timing.
//   3. Non-blocking CLI (--wait opt-in), warmup + median/p95/p99/GFLOP/s + bench-report-v1.1 JSON export.

#include <immintrin.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <random>
#include <string>
#include <vector>

#include "bench_report.hpp"

namespace {

using Clock = std::chrono::steady_clock;

struct ParticleAoS {
    float x, y, z, pad;
};

struct alignas(64) ParticlesSoA {
    std::vector<float> px, py, pz;
    std::vector<float> vx, vy, vz;
};

struct Centers {
    std::vector<float> cx, cy, cz, mass;
};

constexpr float kEpsSq = 1e-2f;
constexpr float kMinDist = 10.0f;

// ~22 FLOPs per (particle, center) interaction (3 sub, 3 mul + 2 add + 1 add eps, 1 div, 1 sqrt,
// 1 max, 1 div, 3 mul, 3 mul, 3 add).
constexpr double kFlopsPerInteraction = 22.0;

void init_data(int n_particles, int n_centers, uint32_t seed, std::vector<ParticleAoS>& pos_aos,
               std::vector<ParticleAoS>& vel_aos, ParticlesSoA& soa, Centers& centers) {
    std::mt19937 rng(seed);
    std::uniform_real_distribution<float> coord_dist(-100.0f, 100.0f);
    std::uniform_real_distribution<float> mass_dist(5.0f, 50.0f);

    centers.cx.resize(static_cast<size_t>(n_centers));
    centers.cy.resize(static_cast<size_t>(n_centers));
    centers.cz.resize(static_cast<size_t>(n_centers));
    centers.mass.resize(static_cast<size_t>(n_centers));
    for (int c = 0; c < n_centers; ++c) {
        centers.cx[static_cast<size_t>(c)] = coord_dist(rng);
        centers.cy[static_cast<size_t>(c)] = coord_dist(rng);
        centers.cz[static_cast<size_t>(c)] = coord_dist(rng);
        centers.mass[static_cast<size_t>(c)] = mass_dist(rng);
    }

    pos_aos.resize(static_cast<size_t>(n_particles));
    vel_aos.resize(static_cast<size_t>(n_particles));
    soa.px.resize(static_cast<size_t>(n_particles));
    soa.py.resize(static_cast<size_t>(n_particles));
    soa.pz.resize(static_cast<size_t>(n_particles));
    soa.vx.assign(static_cast<size_t>(n_particles), 0.0f);
    soa.vy.assign(static_cast<size_t>(n_particles), 0.0f);
    soa.vz.assign(static_cast<size_t>(n_particles), 0.0f);

    for (int p = 0; p < n_particles; ++p) {
        const float x = coord_dist(rng);
        const float y = coord_dist(rng);
        const float z = coord_dist(rng);
        pos_aos[static_cast<size_t>(p)] = {x, y, z, 0.0f};
        vel_aos[static_cast<size_t>(p)] = {0.0f, 0.0f, 0.0f, 0.0f};
        soa.px[static_cast<size_t>(p)] = x;
        soa.py[static_cast<size_t>(p)] = y;
        soa.pz[static_cast<size_t>(p)] = z;
    }
}

void step_scalar_aos(const std::vector<ParticleAoS>& pos, std::vector<ParticleAoS>& vel,
                     const Centers& centers) {
    const int n = static_cast<int>(pos.size());
    const int nc = static_cast<int>(centers.mass.size());
    for (int p = 0; p < n; ++p) {
        float vx = vel[static_cast<size_t>(p)].x;
        float vy = vel[static_cast<size_t>(p)].y;
        float vz = vel[static_cast<size_t>(p)].z;
        const float px = pos[static_cast<size_t>(p)].x;
        const float py = pos[static_cast<size_t>(p)].y;
        const float pz = pos[static_cast<size_t>(p)].z;
        for (int c = 0; c < nc; ++c) {
            const float dx = centers.cx[static_cast<size_t>(c)] - px;
            const float dy = centers.cy[static_cast<size_t>(c)] - py;
            const float dz = centers.cz[static_cast<size_t>(c)] - pz;
            const float sq = dx * dx + dy * dy + dz * dz + kEpsSq;
            const float dist = std::max(std::sqrt(sq), kMinDist);
            const float scale = centers.mass[static_cast<size_t>(c)] / (sq * dist);
            vx += dx * scale;
            vy += dy * scale;
            vz += dz * scale;
        }
        vel[static_cast<size_t>(p)].x = vx;
        vel[static_cast<size_t>(p)].y = vy;
        vel[static_cast<size_t>(p)].z = vz;
    }
}

void step_scalar_soa(ParticlesSoA& soa, const Centers& centers) {
    const int n = static_cast<int>(soa.px.size());
    const int nc = static_cast<int>(centers.mass.size());
    const float* __restrict__ px = soa.px.data();
    const float* __restrict__ py = soa.py.data();
    const float* __restrict__ pz = soa.pz.data();
    float* __restrict__ vx = soa.vx.data();
    float* __restrict__ vy = soa.vy.data();
    float* __restrict__ vz = soa.vz.data();
    for (int p = 0; p < n; ++p) {
        float avx = vx[p], avy = vy[p], avz = vz[p];
        const float apx = px[p], apy = py[p], apz = pz[p];
        for (int c = 0; c < nc; ++c) {
            const float dx = centers.cx[static_cast<size_t>(c)] - apx;
            const float dy = centers.cy[static_cast<size_t>(c)] - apy;
            const float dz = centers.cz[static_cast<size_t>(c)] - apz;
            const float sq = dx * dx + dy * dy + dz * dz + kEpsSq;
            const float dist = std::max(std::sqrt(sq), kMinDist);
            const float scale = centers.mass[static_cast<size_t>(c)] / (sq * dist);
            avx += dx * scale;
            avy += dy * scale;
            avz += dz * scale;
        }
        vx[p] = avx;
        vy[p] = avy;
        vz[p] = avz;
    }
}

void step_sse_soa(ParticlesSoA& soa, const Centers& centers) {
    const int n = static_cast<int>(soa.px.size());
    const int nc = static_cast<int>(centers.mass.size());
    const __m128 eps = _mm_set1_ps(kEpsSq);
    const __m128 min_d = _mm_set1_ps(kMinDist);
    int p = 0;
    for (; p + 4 <= n; p += 4) {
        __m128 vx = _mm_loadu_ps(soa.vx.data() + p);
        __m128 vy = _mm_loadu_ps(soa.vy.data() + p);
        __m128 vz = _mm_loadu_ps(soa.vz.data() + p);
        const __m128 px = _mm_loadu_ps(soa.px.data() + p);
        const __m128 py = _mm_loadu_ps(soa.py.data() + p);
        const __m128 pz = _mm_loadu_ps(soa.pz.data() + p);
        for (int c = 0; c < nc; ++c) {
            const __m128 dx = _mm_sub_ps(_mm_set1_ps(centers.cx[static_cast<size_t>(c)]), px);
            const __m128 dy = _mm_sub_ps(_mm_set1_ps(centers.cy[static_cast<size_t>(c)]), py);
            const __m128 dz = _mm_sub_ps(_mm_set1_ps(centers.cz[static_cast<size_t>(c)]), pz);
            const __m128 sq = _mm_add_ps(_mm_add_ps(_mm_mul_ps(dx, dx), _mm_mul_ps(dy, dy)),
                                         _mm_add_ps(_mm_mul_ps(dz, dz), eps));
            const __m128 dist = _mm_max_ps(_mm_sqrt_ps(sq), min_d);
            const __m128 scale = _mm_div_ps(_mm_set1_ps(centers.mass[static_cast<size_t>(c)]),
                                            _mm_mul_ps(sq, dist));
            vx = _mm_add_ps(vx, _mm_mul_ps(dx, scale));
            vy = _mm_add_ps(vy, _mm_mul_ps(dy, scale));
            vz = _mm_add_ps(vz, _mm_mul_ps(dz, scale));
        }
        _mm_storeu_ps(soa.vx.data() + p, vx);
        _mm_storeu_ps(soa.vy.data() + p, vy);
        _mm_storeu_ps(soa.vz.data() + p, vz);
    }
    for (; p < n; ++p) {
        for (int c = 0; c < nc; ++c) {
            const float dx = centers.cx[static_cast<size_t>(c)] - soa.px[static_cast<size_t>(p)];
            const float dy = centers.cy[static_cast<size_t>(c)] - soa.py[static_cast<size_t>(p)];
            const float dz = centers.cz[static_cast<size_t>(c)] - soa.pz[static_cast<size_t>(p)];
            const float sq = dx * dx + dy * dy + dz * dz + kEpsSq;
            const float dist = std::max(std::sqrt(sq), kMinDist);
            const float scale = centers.mass[static_cast<size_t>(c)] / (sq * dist);
            soa.vx[static_cast<size_t>(p)] += dx * scale;
            soa.vy[static_cast<size_t>(p)] += dy * scale;
            soa.vz[static_cast<size_t>(p)] += dz * scale;
        }
    }
}

#ifdef __AVX2__
void step_avx2_soa(ParticlesSoA& soa, const Centers& centers) {
    const int n = static_cast<int>(soa.px.size());
    const int nc = static_cast<int>(centers.mass.size());
    const __m256 eps = _mm256_set1_ps(kEpsSq);
    const __m256 min_d = _mm256_set1_ps(kMinDist);
    int p = 0;
    for (; p + 8 <= n; p += 8) {
        __m256 vx = _mm256_loadu_ps(soa.vx.data() + p);
        __m256 vy = _mm256_loadu_ps(soa.vy.data() + p);
        __m256 vz = _mm256_loadu_ps(soa.vz.data() + p);
        const __m256 px = _mm256_loadu_ps(soa.px.data() + p);
        const __m256 py = _mm256_loadu_ps(soa.py.data() + p);
        const __m256 pz = _mm256_loadu_ps(soa.pz.data() + p);
        for (int c = 0; c < nc; ++c) {
            const __m256 dx = _mm256_sub_ps(_mm256_set1_ps(centers.cx[static_cast<size_t>(c)]), px);
            const __m256 dy = _mm256_sub_ps(_mm256_set1_ps(centers.cy[static_cast<size_t>(c)]), py);
            const __m256 dz = _mm256_sub_ps(_mm256_set1_ps(centers.cz[static_cast<size_t>(c)]), pz);
#ifdef __FMA__
            __m256 sq = _mm256_fmadd_ps(dx, dx, eps);
            sq = _mm256_fmadd_ps(dy, dy, sq);
            sq = _mm256_fmadd_ps(dz, dz, sq);
#else
            const __m256 sq =
                    _mm256_add_ps(_mm256_add_ps(_mm256_mul_ps(dx, dx), _mm256_mul_ps(dy, dy)),
                                  _mm256_add_ps(_mm256_mul_ps(dz, dz), eps));
#endif
            const __m256 dist = _mm256_max_ps(_mm256_sqrt_ps(sq), min_d);
            const __m256 scale = _mm256_div_ps(_mm256_set1_ps(centers.mass[static_cast<size_t>(c)]),
                                               _mm256_mul_ps(sq, dist));
#ifdef __FMA__
            vx = _mm256_fmadd_ps(dx, scale, vx);
            vy = _mm256_fmadd_ps(dy, scale, vy);
            vz = _mm256_fmadd_ps(dz, scale, vz);
#else
            vx = _mm256_add_ps(vx, _mm256_mul_ps(dx, scale));
            vy = _mm256_add_ps(vy, _mm256_mul_ps(dy, scale));
            vz = _mm256_add_ps(vz, _mm256_mul_ps(dz, scale));
#endif
        }
        _mm256_storeu_ps(soa.vx.data() + p, vx);
        _mm256_storeu_ps(soa.vy.data() + p, vy);
        _mm256_storeu_ps(soa.vz.data() + p, vz);
    }
    for (; p < n; ++p) {
        for (int c = 0; c < nc; ++c) {
            const float dx = centers.cx[static_cast<size_t>(c)] - soa.px[static_cast<size_t>(p)];
            const float dy = centers.cy[static_cast<size_t>(c)] - soa.py[static_cast<size_t>(p)];
            const float dz = centers.cz[static_cast<size_t>(c)] - soa.pz[static_cast<size_t>(p)];
            const float sq = dx * dx + dy * dy + dz * dz + kEpsSq;
            const float dist = std::max(std::sqrt(sq), kMinDist);
            const float scale = centers.mass[static_cast<size_t>(c)] / (sq * dist);
            soa.vx[static_cast<size_t>(p)] += dx * scale;
            soa.vy[static_cast<size_t>(p)] += dy * scale;
            soa.vz[static_cast<size_t>(p)] += dz * scale;
        }
    }
}
#endif

#ifdef __AVX512F__
void step_avx512_soa(ParticlesSoA& soa, const Centers& centers) {
    const int n = static_cast<int>(soa.px.size());
    const int nc = static_cast<int>(centers.mass.size());
    const __m512 eps = _mm512_set1_ps(kEpsSq);
    const __m512 min_d = _mm512_set1_ps(kMinDist);
    int p = 0;
    for (; p + 16 <= n; p += 16) {
        __m512 vx = _mm512_loadu_ps(soa.vx.data() + p);
        __m512 vy = _mm512_loadu_ps(soa.vy.data() + p);
        __m512 vz = _mm512_loadu_ps(soa.vz.data() + p);
        const __m512 px = _mm512_loadu_ps(soa.px.data() + p);
        const __m512 py = _mm512_loadu_ps(soa.py.data() + p);
        const __m512 pz = _mm512_loadu_ps(soa.pz.data() + p);
        for (int c = 0; c < nc; ++c) {
            const __m512 dx = _mm512_sub_ps(_mm512_set1_ps(centers.cx[static_cast<size_t>(c)]), px);
            const __m512 dy = _mm512_sub_ps(_mm512_set1_ps(centers.cy[static_cast<size_t>(c)]), py);
            const __m512 dz = _mm512_sub_ps(_mm512_set1_ps(centers.cz[static_cast<size_t>(c)]), pz);
            __m512 sq = _mm512_fmadd_ps(dx, dx, eps);
            sq = _mm512_fmadd_ps(dy, dy, sq);
            sq = _mm512_fmadd_ps(dz, dz, sq);
            const __m512 dist = _mm512_max_ps(_mm512_sqrt_ps(sq), min_d);
            const __m512 scale = _mm512_div_ps(_mm512_set1_ps(centers.mass[static_cast<size_t>(c)]),
                                               _mm512_mul_ps(sq, dist));
            vx = _mm512_fmadd_ps(dx, scale, vx);
            vy = _mm512_fmadd_ps(dy, scale, vy);
            vz = _mm512_fmadd_ps(dz, scale, vz);
        }
        _mm512_storeu_ps(soa.vx.data() + p, vx);
        _mm512_storeu_ps(soa.vy.data() + p, vy);
        _mm512_storeu_ps(soa.vz.data() + p, vz);
    }
    for (; p < n; ++p) {
        for (int c = 0; c < nc; ++c) {
            const float dx = centers.cx[static_cast<size_t>(c)] - soa.px[static_cast<size_t>(p)];
            const float dy = centers.cy[static_cast<size_t>(c)] - soa.py[static_cast<size_t>(p)];
            const float dz = centers.cz[static_cast<size_t>(c)] - soa.pz[static_cast<size_t>(p)];
            const float sq = dx * dx + dy * dy + dz * dz + kEpsSq;
            const float dist = std::max(std::sqrt(sq), kMinDist);
            const float scale = centers.mass[static_cast<size_t>(c)] / (sq * dist);
            soa.vx[static_cast<size_t>(p)] += dx * scale;
            soa.vy[static_cast<size_t>(p)] += dy * scale;
            soa.vz[static_cast<size_t>(p)] += dz * scale;
        }
    }
}
#endif

struct VariantResult {
    std::string name;
    double median_us = 0.0;
    double p95_us = 0.0;
    double p99_us = 0.0;
    double min_us = 0.0;
    double gflops = 0.0;
    double speedup = 1.0;
    double max_abs_err = 0.0;
};

template <class Fn>
VariantResult run_variant(const std::string& name, int n_particles, int n_centers, int warmup,
                          int iters, const std::vector<ParticleAoS>& ref_vel, ParticlesSoA& soa,
                          Fn&& fn, bool is_aos = false,
                          std::vector<ParticleAoS>* aos_vel = nullptr) {
    // 1) Equivalence verification on a single clean pass (must be finite and match scalar AoS).
    fn();
    double max_err = 0.0;
    for (int p = 0; p < n_particles; ++p) {
        const float vx =
                is_aos ? (*aos_vel)[static_cast<size_t>(p)].x : soa.vx[static_cast<size_t>(p)];
        const float vy =
                is_aos ? (*aos_vel)[static_cast<size_t>(p)].y : soa.vy[static_cast<size_t>(p)];
        const float vz =
                is_aos ? (*aos_vel)[static_cast<size_t>(p)].z : soa.vz[static_cast<size_t>(p)];
        if (!std::isfinite(vx) || !std::isfinite(vy) || !std::isfinite(vz)) {
            std::cerr << "FAIL: non-finite velocity produced by " << name << " at p=" << p << "\n";
            std::exit(2);
        }
        max_err = std::max(max_err,
                           static_cast<double>(std::fabs(vx - ref_vel[static_cast<size_t>(p)].x)));
        max_err = std::max(max_err,
                           static_cast<double>(std::fabs(vy - ref_vel[static_cast<size_t>(p)].y)));
        max_err = std::max(max_err,
                           static_cast<double>(std::fabs(vz - ref_vel[static_cast<size_t>(p)].z)));
    }
    if (max_err > 1e-3) {
        std::cerr << "FAIL: numerical mismatch for " << name << " max_abs_err=" << max_err << "\n";
        std::exit(3);
    }

    // 2) Timed steady-state benchmark.
    for (int w = 0; w < warmup; ++w) fn();
    std::vector<double> us;
    us.reserve(static_cast<size_t>(iters));
    for (int i = 0; i < iters; ++i) {
        const auto t0 = Clock::now();
        fn();
        const auto t1 = Clock::now();
        us.push_back(std::chrono::duration<double, std::micro>(t1 - t0).count());
    }
    std::sort(us.begin(), us.end());
    auto pct = [&](double q) {
        return us[static_cast<size_t>(std::min<double>(us.size() - 1, q * (us.size() - 1)))];
    };
    VariantResult r;
    r.name = name;
    r.min_us = us.front();
    r.median_us = pct(0.50);
    r.p95_us = pct(0.95);
    r.p99_us = pct(0.99);
    const double total_flops = static_cast<double>(n_particles) * static_cast<double>(n_centers) *
                               kFlopsPerInteraction;
    r.gflops = r.median_us > 0.0 ? (total_flops / (r.median_us * 1e-6)) / 1e9 : 0.0;
    r.max_abs_err = max_err;
    return r;
}

} // namespace

int main(int argc, char** argv) {
    // Non-multiple-of-16 default exercises SIMD tail handling as well.
    int n_particles = 65539;
    int n_centers = 16;
    int iters = 40;
    bool wait_attach = false;
    std::string json_out;
    std::string git_sha = "unknown";
    std::string cpu_model = "x86_64";
    std::string os_label = "Linux";
    std::string host_fp;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--particles" && i + 1 < argc)
            n_particles = std::atoi(argv[++i]);
        else if (arg == "--centers" && i + 1 < argc)
            n_centers = std::atoi(argv[++i]);
        else if (arg == "--iters" && i + 1 < argc)
            iters = std::atoi(argv[++i]);
        else if (arg == "--wait")
            wait_attach = true;
        else if (arg == "--json" && i + 1 < argc)
            json_out = argv[++i];
        else if (arg == "--git-sha" && i + 1 < argc)
            git_sha = argv[++i];
        else if (arg == "--cpu" && i + 1 < argc)
            cpu_model = argv[++i];
        else if (arg == "--os" && i + 1 < argc)
            os_label = argv[++i];
        else if (arg == "--host-fp" && i + 1 < argc)
            host_fp = argv[++i];
    }

    if (wait_attach) {
        std::puts("Press Enter to start...");
        (void)std::getchar();
    }

    const uint32_t seed = 20261219U;
    std::vector<ParticleAoS> pos_aos, vel_aos;
    ParticlesSoA base_soa;
    Centers centers;
    init_data(n_particles, n_centers, seed, pos_aos, vel_aos, base_soa, centers);

    // Reference scalar AoS pass for equivalence verification.
    auto ref_vel = vel_aos;
    step_scalar_aos(pos_aos, ref_vel, centers);

    std::vector<VariantResult> results;
    {
        auto work_vel = vel_aos;
        results.push_back(run_variant(
                "scalar_aos", n_particles, n_centers, 5, iters, ref_vel, base_soa,
                [&]() { step_scalar_aos(pos_aos, work_vel, centers); }, true, &work_vel));
    }
    {
        auto work_soa = base_soa;
        results.push_back(run_variant("scalar_soa", n_particles, n_centers, 5, iters, ref_vel,
                                      work_soa, [&]() { step_scalar_soa(work_soa, centers); }));
    }
    {
        auto work_soa = base_soa;
        results.push_back(run_variant("sse_soa", n_particles, n_centers, 5, iters, ref_vel,
                                      work_soa, [&]() { step_sse_soa(work_soa, centers); }));
    }
#ifdef __AVX2__
    {
        auto work_soa = base_soa;
        results.push_back(run_variant("avx2_fma_soa", n_particles, n_centers, 5, iters, ref_vel,
                                      work_soa, [&]() { step_avx2_soa(work_soa, centers); }));
    }
#endif
#ifdef __AVX512F__
    {
        auto work_soa = base_soa;
        results.push_back(run_variant("avx512_fma_soa", n_particles, n_centers, 5, iters, ref_vel,
                                      work_soa, [&]() { step_avx512_soa(work_soa, centers); }));
    }
#endif

    const double base_us = results.front().median_us;
    std::printf("SIMD Particle-Force Benchmark (particles=%d, centers=%d, iters=%d)\n", n_particles,
                n_centers, iters);
    for (auto& r : results) {
        r.speedup = r.median_us > 0.0 ? base_us / r.median_us : 0.0;
        std::printf(
                "%-16s median=%8.1f us  p95=%8.1f  p99=%8.1f  gflops=%6.2f  speedup=%5.2fx  "
                "max_err=%.2e\n",
                r.name.c_str(), r.median_us, r.p95_us, r.p99_us, r.gflops, r.speedup,
                r.max_abs_err);
    }

    if (!json_out.empty()) {
        xlab::bench::Report rep("lowlevel",
                                "SIMD Particle-Force Benchmark (AoS/SoA/SSE/AVX2/AVX-512)", seed,
                                "1.1");
        rep.set_env(os_label, cpu_model, git_sha);
        if (!host_fp.empty()) rep.add_env("host_fingerprint", host_fp);
        rep.set_suite("simd");
        rep.add_summary("particles", n_particles);
        rep.add_summary("centers", n_centers);
        rep.add_summary("iters", iters);
        rep.add_note(
                "Deterministic non-zero init + epsilon softening; verified against scalar_aos.");
        rep.add_metric_spec("median_us", {"lower_is_better", "us", 5.0, 15.0});
        rep.add_metric_spec("gflops", {"higher_is_better", "GFLOP/s", 5.0, 15.0});
        rep.add_metric_spec("speedup_vs_scalar_aos", {"higher_is_better", "x", 5.0, 15.0});
        auto& sec = rep.add_section("Particle-Force SIMD Matrix");
        for (const auto& r : results) {
            sec.add_row(r.name)
                    .set("median_us", std::round(r.median_us * 10.0) / 10.0)
                    .set("p95_us", std::round(r.p95_us * 10.0) / 10.0)
                    .set("p99_us", std::round(r.p99_us * 10.0) / 10.0)
                    .set("gflops", std::round(r.gflops * 100.0) / 100.0)
                    .set("speedup_vs_scalar_aos", std::round(r.speedup * 100.0) / 100.0)
                    .set("max_abs_err", r.max_abs_err);
        }
        rep.write_atomic(json_out);
        std::printf("BENCH_REPORT=%s\n", json_out.c_str());
    }
    return 0;
}
