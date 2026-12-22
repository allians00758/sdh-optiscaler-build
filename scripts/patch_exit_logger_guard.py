#!/usr/bin/env python3
"""Guard late default-logger calls in OptiScaler, without changing FG or Live."""
import re
import sys
from pathlib import Path
root=Path(sys.argv[1])
h=root/"external/spdlog/include/spdlog/spdlog.h"
i=root/"external/spdlog/include/spdlog/spdlog-inl.h"
cpp=root/"OptiScaler/Logger.cpp"
def once(s, old, new):
    if s.count(old)!=1:
        raise RuntimeError("Unexpected source anchor: "+repr(old))
    return s.replace(old,new,1)
a=h.read_text(encoding="utf-8")
b=i.read_text(encoding="utf-8")
c=cpp.read_text(encoding="utf-8")
a=once(a,"#include <chrono>","#include <atomic>\n#include <chrono>")
a=once(a,"SPDLOG_API spdlog::logger *default_logger_raw();",'''SPDLOG_API spdlog::logger *default_logger_raw();

// The host's external hooks may still log after CloseLogger. Once the
// default logging API is closed, do not touch the registry again.
inline std::atomic<bool> sdh_default_logging_closed{false};
inline spdlog::logger* sdh_try_default_logger_raw() {
    if (sdh_default_logging_closed.load(std::memory_order_acquire)) return nullptr;
    return default_logger_raw();
}''')
a,n=re.subn(r'^    default_logger_raw\(\)->(.*);$',r'    if (auto* sdh_logger = sdh_try_default_logger_raw()) sdh_logger->\1;',a,flags=re.M)
if n!=24:
    raise RuntimeError(f"Expected 24 logging wrappers, got {n}")
# Guard default macros only; leave caller-owned logger macros intact.
for name in ("TRACE","DEBUG","INFO","WARN","ERROR","CRITICAL"):
    old=f"#define SPDLOG_{name}(...) SPDLOG_LOGGER_{name}(spdlog::default_logger_raw(), __VA_ARGS__)"
    new=f"#define SPDLOG_{name}(...) do {{ if (auto* sdh_logger = spdlog::sdh_try_default_logger_raw()) SPDLOG_LOGGER_{name}(sdh_logger, __VA_ARGS__); }} while (false)"
    a=once(a,old,new)
b=once(b,"SPDLOG_INLINE void dump_backtrace() { default_logger_raw()->dump_backtrace(); }",
    "SPDLOG_INLINE void dump_backtrace() { if (auto* logger = sdh_try_default_logger_raw()) logger->dump_backtrace(); }")
b=once(b,"SPDLOG_INLINE level::level_enum get_level() { return default_logger_raw()->level(); }",
    "SPDLOG_INLINE level::level_enum get_level() { auto* logger = sdh_try_default_logger_raw(); return logger ? logger->level() : level::off; }")
b=once(b,"    return default_logger_raw()->should_log(log_level);",
    "    auto* logger = sdh_try_default_logger_raw();\n    return logger && logger->should_log(log_level);")
c=once(c,"    spdlog::default_logger()->flush();\n    spdlog::shutdown();",'''    // Idempotent close: prevent late hooks from dereferencing a null logger.
    if (spdlog::sdh_default_logging_closed.exchange(true, std::memory_order_acq_rel))
        return;
    if (auto logger = spdlog::default_logger())
        logger->flush();
    spdlog::shutdown();''')
for path,data in ((h,a),(i,b),(cpp,c)):
    path.write_text(data,encoding="utf-8")
print("SDH exit guard: 24 default logger wrappers, 6 macros, null-safe close")
