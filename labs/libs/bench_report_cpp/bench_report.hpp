// Zero-dependency C++17 single-header emitter for the xlab `bench-report-v1` (1.0/1.1) contract.
//
// Usage:
//   xlab::bench::Report rep("tinykv", "TinyKV MemTable Benchmark", 42);
//   rep.set_env("Linux 4.19 (x86_64)", "Intel Xeon", "abc1234");
//   rep.add_summary("suite", "quick");
//   auto& sec = rep.add_section("Throughput");
//   sec.add_row("seq_put").set("mops_s", 1.25).set("p99_ns", 820.0);
//   rep.write_atomic(".local/bench-report.json");
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace xlab::bench {

using Scalar = std::variant<std::string, int64_t, double, bool>;

inline std::string escape_json(const std::string& input) {
    std::string out;
    out.reserve(input.size() + 8);
    for (unsigned char c : input) {
        switch (c) {
            case '"':
                out += "\\\"";
                break;
            case '\\':
                out += "\\\\";
                break;
            case '\b':
                out += "\\b";
                break;
            case '\f':
                out += "\\f";
                break;
            case '\n':
                out += "\\n";
                break;
            case '\r':
                out += "\\r";
                break;
            case '\t':
                out += "\\t";
                break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned>(c));
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(c));
                }
        }
    }
    return out;
}

inline void write_scalar(std::ostringstream& os, const Scalar& val) {
    if (std::holds_alternative<std::string>(val)) {
        os << '"' << escape_json(std::get<std::string>(val)) << '"';
    } else if (std::holds_alternative<int64_t>(val)) {
        os << std::get<int64_t>(val);
    } else if (std::holds_alternative<bool>(val)) {
        os << (std::get<bool>(val) ? "true" : "false");
    } else {
        double d = std::get<double>(val);
        if (!std::isfinite(d)) {
            throw std::invalid_argument("bench-report-v1 forbids NaN/Inf metric values");
        }
        os << std::setprecision(12) << d;
    }
}

class Row {
   public:
    explicit Row(std::string label) : label_(std::move(label)) {}

    Row& set(std::string key, const char* value) {
        return set(std::move(key), std::string(value));
    }
    Row& set(std::string key, std::string value) {
        metrics_.emplace_back(std::move(key), Scalar(std::move(value)));
        return *this;
    }
    Row& set(std::string key, int64_t value) {
        metrics_.emplace_back(std::move(key), Scalar(value));
        return *this;
    }
    Row& set(std::string key, int value) { return set(std::move(key), static_cast<int64_t>(value)); }
    Row& set(std::string key, double value) {
        metrics_.emplace_back(std::move(key), Scalar(value));
        return *this;
    }
    Row& set(std::string key, bool value) {
        metrics_.emplace_back(std::move(key), Scalar(value));
        return *this;
    }

    const std::string& label() const { return label_; }
    const std::vector<std::pair<std::string, Scalar>>& metrics() const { return metrics_; }

   private:
    std::string label_;
    std::vector<std::pair<std::string, Scalar>> metrics_;
};

class Section {
   public:
    explicit Section(std::string heading) : heading_(std::move(heading)) {}

    Row& add_row(std::string label) {
        rows_.emplace_back(std::move(label));
        return rows_.back();
    }

    const std::string& heading() const { return heading_; }
    const std::vector<Row>& rows() const { return rows_; }

   private:
    std::string heading_;
    std::vector<Row> rows_;
};

struct MetricSpec {
    std::string direction;  // "lower_is_better" | "higher_is_better" | "info"
    std::string unit;
    double warn_pct = -1.0;
    double fail_pct = -1.0;
};

class Report {
   public:
    Report(std::string lab, std::string title, int64_t seed, std::string schema_version = "1.1")
        : schema_version_(std::move(schema_version)),
          lab_(std::move(lab)),
          title_(std::move(title)),
          seed_(seed) {}

    void set_env(std::string os_name, std::string cpu, std::string git_sha) {
        env_os_ = std::move(os_name);
        env_cpu_ = std::move(cpu);
        env_git_sha_ = std::move(git_sha);
    }

    void add_env(std::string key, Scalar value) {
        extra_env_.emplace_back(std::move(key), std::move(value));
    }
    void add_env(std::string key, const char* value) { add_env(std::move(key), Scalar(std::string(value))); }
    void add_env(std::string key, int value) { add_env(std::move(key), Scalar(static_cast<int64_t>(value))); }

    void set_suite(std::string suite) { suite_ = std::move(suite); }
    void set_generated_at(std::string iso_ts) { generated_at_ = std::move(iso_ts); }
    void add_note(std::string note) { notes_.push_back(std::move(note)); }
    void add_summary(std::string key, Scalar value) {
        summary_.emplace_back(std::move(key), std::move(value));
    }
    void add_summary(std::string key, const char* value) {
        add_summary(std::move(key), Scalar(std::string(value)));
    }
    void add_summary(std::string key, int value) {
        add_summary(std::move(key), Scalar(static_cast<int64_t>(value)));
    }
    void add_metric_spec(std::string key, MetricSpec spec) {
        metric_specs_.emplace_back(std::move(key), std::move(spec));
    }

    Section& add_section(std::string heading) {
        sections_.emplace_back(std::move(heading));
        return sections_.back();
    }

    std::string to_json() const {
        if (lab_.empty() || title_.empty() || env_os_.empty() || env_cpu_.empty() ||
            env_git_sha_.empty()) {
            throw std::invalid_argument("bench-report-v1 missing required lab/title/env fields");
        }
        std::ostringstream os;
        os << "{\n";
        os << "  \"schema_version\": \"" << escape_json(schema_version_) << "\",\n";
        os << "  \"lab\": \"" << escape_json(lab_) << "\",\n";
        os << "  \"title\": \"" << escape_json(title_) << "\",\n";
        os << "  \"seed\": " << seed_ << ",\n";
        os << "  \"env\": {\n";
        os << "    \"os\": \"" << escape_json(env_os_) << "\",\n";
        os << "    \"cpu\": \"" << escape_json(env_cpu_) << "\",\n";
        os << "    \"git_sha\": \"" << escape_json(env_git_sha_) << "\"";
        for (const auto& [k, v] : extra_env_) {
            os << ",\n    \"" << escape_json(k) << "\": ";
            write_scalar(os, v);
        }
        os << "\n  },\n";

        os << "  \"summary\": {";
        for (size_t i = 0; i < summary_.size(); ++i) {
            os << (i == 0 ? "\n" : ",\n") << "    \"" << escape_json(summary_[i].first) << "\": ";
            write_scalar(os, summary_[i].second);
        }
        os << (summary_.empty() ? "},\n" : "\n  },\n");

        os << "  \"sections\": [";
        for (size_t s = 0; s < sections_.size(); ++s) {
            os << (s == 0 ? "\n" : ",\n") << "    {\n";
            os << "      \"heading\": \"" << escape_json(sections_[s].heading()) << "\",\n";
            os << "      \"rows\": [";
            const auto& rows = sections_[s].rows();
            for (size_t r = 0; r < rows.size(); ++r) {
                os << (r == 0 ? "\n" : ",\n") << "        {\n";
                os << "          \"label\": \"" << escape_json(rows[r].label()) << "\",\n";
                os << "          \"metrics\": {";
                const auto& m = rows[r].metrics();
                for (size_t k = 0; k < m.size(); ++k) {
                    os << (k == 0 ? " " : ", ") << '"' << escape_json(m[k].first) << "\": ";
                    write_scalar(os, m[k].second);
                }
                os << (m.empty() ? "}\n" : " }\n");
                os << "        }";
            }
            os << (rows.empty() ? "]\n" : "\n      ]\n");
            os << "    }";
        }
        os << (sections_.empty() ? "]" : "\n  ]");

        if (!generated_at_.empty()) {
            os << ",\n  \"generated_at\": \"" << escape_json(generated_at_) << "\"";
        }
        if (!suite_.empty()) {
            os << ",\n  \"suite\": \"" << escape_json(suite_) << "\"";
        }
        if (!notes_.empty()) {
            os << ",\n  \"notes\": [";
            for (size_t i = 0; i < notes_.size(); ++i) {
                os << (i == 0 ? "" : ", ") << '"' << escape_json(notes_[i]) << '"';
            }
            os << "]";
        }
        if (!metric_specs_.empty()) {
            os << ",\n  \"metric_specs\": {";
            for (size_t i = 0; i < metric_specs_.size(); ++i) {
                const auto& [name, sp] = metric_specs_[i];
                os << (i == 0 ? "\n" : ",\n") << "    \"" << escape_json(name)
                   << "\": {\"direction\": \"" << escape_json(sp.direction) << "\"";
                if (!sp.unit.empty()) {
                    os << ", \"unit\": \"" << escape_json(sp.unit) << "\"";
                }
                if (sp.warn_pct >= 0.0) {
                    os << ", \"warn_pct\": " << sp.warn_pct;
                }
                if (sp.fail_pct >= 0.0) {
                    os << ", \"fail_pct\": " << sp.fail_pct;
                }
                os << "}";
            }
            os << "\n  }";
        }
        os << "\n}\n";
        return os.str();
    }

    void write_atomic(const std::filesystem::path& target) const {
        if (target.has_parent_path()) {
            std::filesystem::create_directories(target.parent_path());
        }
        auto tmp = target;
        tmp += ".tmp";
        {
            std::ofstream ofs(tmp, std::ios::binary | std::ios::trunc);
            if (!ofs) {
                throw std::runtime_error("failed to open temp report file: " + tmp.string());
            }
            const std::string payload = to_json();
            ofs.write(payload.data(), static_cast<std::streamsize>(payload.size()));
            if (!ofs) {
                throw std::runtime_error("failed to write temp report file: " + tmp.string());
            }
        }
        std::filesystem::rename(tmp, target);
    }

   private:
    std::string schema_version_;
    std::string lab_;
    std::string title_;
    int64_t seed_;
    std::string env_os_;
    std::string env_cpu_;
    std::string env_git_sha_;
    std::vector<std::pair<std::string, Scalar>> extra_env_;
    std::vector<std::pair<std::string, Scalar>> summary_;
    std::vector<Section> sections_;
    std::string generated_at_;
    std::string suite_;
    std::vector<std::string> notes_;
    std::vector<std::pair<std::string, MetricSpec>> metric_specs_;
};

}  // namespace xlab::bench
