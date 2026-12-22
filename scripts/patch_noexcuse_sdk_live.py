#!/usr/bin/env python3
"""SDH-owned adapter for an external OptiScaler SDK tab; no external provider code included."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
impl=root/"OptiScaler/plugins/PluginApi.cpp"
header=root/"OptiScaler/plugins/PluginApi.h"
bridge=root/"OptiScaler/menu/SDHLiveBridge.inc"
def once(s, old, new):
    if s.count(old)!=1:
        raise RuntimeError("Unexpected upstream anchor: "+repr(old[:100]))
    return s.replace(old,new,1)
p=impl.read_text(encoding="utf-8")
h=header.read_text(encoding="utf-8")
b=bridge.read_text(encoding="utf-8")
p=once(p,'#include <charconv>','#include <charconv>\n#include <map>\n#include <string_view>')
p=once(p,'thread_local TabDrawState* _draw = nullptr;', '''thread_local TabDrawState* _draw = nullptr;

// Only populated during an explicit SDH render-thread transaction, never
// while drawing actual ImGui widgets. Uses the public SDK callback contract.
struct SdhWidgetTransaction
{
    std::string key;
    int requested = 0;
    bool write = false;
    bool disabled = false;
    std::map<std::string,int> observed;
};
thread_local SdhWidgetTransaction* _sdhWidget = nullptr;

static const char* SdhWidgetKey(const char* label)
{
    if (!label) return nullptr;
    const std::string_view text(label);
    const auto pos = text.rfind("##");
    if (pos == std::string_view::npos) return nullptr;
    const auto id = text.substr(pos + 2);
    if (id == "ne_fg_mode") return "mode";
    if (id == "ne_fg_dfg_auto") return "auto_target";
    if (id == "ne_fg_dfg_tgt") return "target";
    if (id == "ne_fg_vrr") return "vrr";
    if (id == "ne_fg_vrr_hz") return "hz";
    if (id == "ne_fg_tearfree") return "tearfree";
    if (id == "ne_fg_depth") return "depth";
    if (id == "ne_fg_halo") return "halo";
    if (id == "ne_fg_antighost") return "antighost";
    if (id == "ne_fg_r2") return "profile";
    return nullptr;
}
static bool SdhWidgetValue(const char* label, int& value, int lo, int hi, const bool* disabled = nullptr)
{
    const char* key = SdhWidgetKey(label);
    if (!_sdhWidget || !key) return false;
    _sdhWidget->observed[key] = value;
    const int next = _sdhWidget->requested;
    if (!_sdhWidget->write || _sdhWidget->key != key || _sdhWidget->disabled ||
        next < lo || next > hi || (disabled && disabled[next]) || next == value)
        return false;
    value = next;
    return true;
}''')
p=once(p,'void Api_Disabled(bool disabled)\n{','void Api_Disabled(bool disabled)\n{\n    if (_sdhWidget) { _sdhWidget->disabled = disabled; return; }')
p=once(p,'bool Api_Checkbox(const char* label, bool* value)\n{','''bool Api_Checkbox(const char* label, bool* value)
{
    if (_sdhWidget) {
        if (!value) return false;
        int v = *value ? 1 : 0;
        const bool changed = SdhWidgetValue(label, v, 0, 1);
        if (changed) *value = v != 0;
        return changed;
    }''')
p=once(p,'bool Api_SliderInt(const char* label, int32_t* value, int32_t min, int32_t max, const char* format)\n{','''bool Api_SliderInt(const char* label, int32_t* value, int32_t min, int32_t max, const char* format)
{
    if (_sdhWidget) {
        if (!value) return false;
        int v = *value;
        const bool changed = SdhWidgetValue(label, v, min, max);
        if (changed) *value = v;
        return changed;
    }''')
p=once(p,'const bool* itemDisabled)\n{\n    if (_draw == nullptr','''const bool* itemDisabled)
{
    if (_sdhWidget) {
        if (!current || itemCount <= 0) return false;
        int v = *current;
        const bool changed = SdhWidgetValue(label, v, 0, itemCount - 1, itemDisabled);
        if (changed) *current = v;
        return changed;
    }
    if (_draw == nullptr''')
p += '''
// Read or apply a supported external SDK widget, then invoke a separate
// read-only pass. A config write alone is never reported as a Live success.
std::string PluginApi::SdhNoExcuseControl(const std::string& key, int value, bool write)
{
    if (_draw || _sdhWidget) return "ok=0\\nerror=plugin_draw_busy\\n";
    std::shared_ptr<PluginTab> tab;
    {
        std::lock_guard<std::mutex> lock(_mutex);
        for (const auto& item : _tabs) {
            if (item->name == "NoExcuse-FG" && item->plugin->name == "NoExcuse-FG" && !item->faulted) {
                if (tab) return "ok=0\\nerror=ambiguous_noexcuse_tab\\n";
                tab = item;
            }
        }
    }
    if (!tab) return "ok=0\\nerror=noexcuse_sdk_tab_unavailable\\n";
    auto execute = [&](SdhWidgetTransaction& context) {
        _sdhWidget = &context;
        const bool ok = CallDraw(tab->draw, tab->userData);
        _sdhWidget = nullptr;
        if (!ok) {
            tab->faulted = true;
            LOG_ERROR("SDH: NoExcuse SDK callback faulted");
        }
        return ok;
    };
    SdhWidgetTransaction before;
    if (!execute(before)) return "ok=0\\nerror=noexcuse_sdk_callback_fault\\n";
    if (write) {
        const auto old = before.observed.find(key);
        if (old == before.observed.end()) return "ok=0\\nerror=noexcuse_widget_unavailable\\n";
        if (old->second != value) {
            SdhWidgetTransaction change;
            change.key = key; change.requested = value; change.write = true;
            if (!execute(change)) return "ok=0\\nerror=noexcuse_sdk_callback_fault\\n";
        }
    }
    SdhWidgetTransaction after;
    if (!execute(after)) return "ok=0\\nerror=noexcuse_sdk_callback_fault\\n";
    if (write) {
        const auto got = after.observed.find(key);
        if (got == after.observed.end() || got->second != value)
            return "ok=0\\nerror=noexcuse_widget_readback_mismatch\\n";
    }
    std::string result = "ok=1\\napply_stage=noexcuse_sdk_readback\\n";
    for (const auto& [name, observed] : after.observed)
        result += "noexcuse_" + name + "=" + std::to_string(observed) + "\\n";
    return result;
}
'''
h=once(h,'    static bool TakeReInitRequest();','    static bool TakeReInitRequest();\n    static std::string SdhNoExcuseControl(const std::string& key, int value, bool write);')
b=once(b,'#include <State.h>','#include <State.h>\n#include <plugins/PluginApi.h>')
b=once(b,'    auto vals=SdhParse(command);\n','''    auto vals=SdhParse(command);
    if (SdhFlag(vals,"has_noexcuse_control")) {
        // A provider change is deliberately excluded: only an initialized
        // DX12 FFX frame generation provider can receive these commands.
        for (const auto& [name, val] : vals)
            if (name.rfind("has_",0)==0 && name!="has_noexcuse_control" && (val=="1" || val=="true"))
                return "ok=0\\nerror=noexcuse_transaction_must_be_isolated\\n";
        auto& current=State::Instance();
        if (current.api!=DX12 || SdhLower(current.activeFsrFgProvider)!="noexcuse-fg" ||
            current.CurrentFG()==nullptr)
            return "ok=0\\nerror=noexcuse_not_active_live\\n";
        const std::string key=SdhGet(vals,"noexcuse_key");
        if (key=="read") return PluginApi::SdhNoExcuseControl("",0,false);
        const std::string raw=SdhGet(vals,"noexcuse_value");
        int value=0;
        try {
            size_t parsed=0;
            value=std::stoi(raw,&parsed);
            if(parsed!=raw.size()) return "ok=0\\nerror=invalid_noexcuse_value\\n";
        } catch(...) {return "ok=0\\nerror=invalid_noexcuse_value\\n";}
        return PluginApi::SdhNoExcuseControl(key,value,true);
    }
''')
# Mark the capability in the existing snapshot, without claiming readiness:
b=once(b,'if(hasFfx2)snapshot+=",ffx2";','if(hasFfx2)snapshot+=",ffx2";\n            snapshot+=",noexcuse_sdk";')
b=once(b, '            snapshot+="fg_output_active="+std::to_string(static_cast<int>(state.activeFgOutput))+"\\n";', '            snapshot+="fg_output_active="+std::to_string(static_cast<int>(state.activeFgOutput))+"\\n";\n            snapshot+="active_fsrfg_provider="+state.activeFsrFgProvider+"\\n";')
for path,data in ((impl,p),(header,h),(bridge,b)):
    path.write_text(data,encoding="utf-8")
print("SDH NoExcuse external SDK adapter applied; upstream SDK ABI untouched")
