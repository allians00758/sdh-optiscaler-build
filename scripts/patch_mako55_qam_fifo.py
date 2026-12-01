#!/usr/bin/env python3
"""Pinned MAKO 5.5.0 SDH native patch. Validate all source files before writing."""
import hashlib
from pathlib import Path
import re
import sys
root=Path(sys.argv[1])/"engine/mako-render/src/swapchain"
expected={"profile.cpp":"d918b72677422a9d4fc3c28277d7b344b61d1a6c","create.cpp":"bbcca7520a118295ee502f7bff6820faa98a3e40","create_policy.hpp":"fa0cd6167bc5d98f5eaf4f0bf3777ea4aba0af77"}
files={}
for name,sha in expected.items():
    data=(root/name).read_bytes()
    assert hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()==sha, name
    files[name]=data.decode()
def replace(s,pattern,replacement,expected):
    out,n=re.subn(pattern,replacement,s)
    assert n==expected,(pattern,n)
    return out
files["profile.cpp"]=replace(files["profile.cpp"],r"const bool suspended = eligible && focused == false;","const bool suspended = false;",1)
files["profile.cpp"]=replace(files["profile.cpp"],r"const bool confirmedSteamMenuSuspension\s*=\s*this->privateOrderedTransport\s*&&\s*this->gamescopeFocus\.fresh\((?:profileUpdateNow|refreshUpdateNow)\)\s*&&\s*this->gamescopeFocus\.gameFocused == false;","const bool confirmedSteamMenuSuspension = false;",2)
files["create.cpp"]=replace(files["create.cpp"],r"return applySwapchainCreateProvisioning\(\s*profile, maxImages, createInfo,\s*frameGenerationProvisioned, spatialScalingActive,\s*orderedFrameGenerationTransport,\s*profile\.swapchain_image_count_compatibility,\s*directSpatialOutput\s*\);", """const bool originalProvisioning = applySwapchainCreateProvisioning(
        profile, maxImages, createInfo,
        frameGenerationProvisioned, spatialScalingActive,
        orderedFrameGenerationTransport,
        profile.swapchain_image_count_compatibility,
        directSpatialOutput
    );
    if (frameGenerationProvisioned && createInfo.presentMode != VK_PRESENT_MODE_FIFO_KHR) {
        createInfo.presentMode = VK_PRESENT_MODE_FIFO_KHR;
        return true;
    }
    return originalProvisioning;""",1)
files["create_policy.hpp"]=replace(files["create_policy.hpp"],r"(gamescopeScalingPresentContract\(const VkPresentModeKHR intendedPresentMode,\s*const bool gamescopeScalingSurface,\s*const bool privateOrderedTransport,\s*const bool lowerMailboxSupported,\s*const bool refreshKnown,\s*const bool mailboxPresentation = false\) noexcept \{)(?s:.*?)(?=\n    \}\n\n    \[\[nodiscard\]\] inline bool shouldRetrySwapchainWithApplicationMinimum)",r"""\g<1>
        (void)privateOrderedTransport;
        (void)lowerMailboxSupported;
        (void)refreshKnown;
        (void)mailboxPresentation;
        // Force FIFO for ordered transport, preserve non-FG standalone scaling.
        if (!privateOrderedTransport)
            return {.lowerPresentMode = intendedPresentMode};
        return {
            .lowerPresentMode = VK_PRESENT_MODE_FIFO_KHR,
            .compositorPresentMode = gamescopeScalingSurface
                ? std::optional<VkPresentModeKHR>{VK_PRESENT_MODE_FIFO_KHR}
                : std::nullopt,
        };""",1)
for name,source in files.items():
    (root/name).write_bytes(source.encode())
print("PASS: MAKO 5.5.0 exact source QAM and strict ordered FIFO patch")
