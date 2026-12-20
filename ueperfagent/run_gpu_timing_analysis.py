"""Stage21.4A §8 — unified GPU-timing analysis entry.

Chains the native export provider (unreal_insights_native_export_provider) and
the pass cost analysis (gpu_pass_cost_analysis) into a single read-only
pipeline:

    .utrace  ->  UnrealInsights.exe headless export  ->  timer_statistics_gpu.csv
             ->  gpu_pass_cost_analysis  ->  gpu_pass_cost_ranking_v2.json

This is the GPU-timing leg of the unified performance diagnosis. It reuses the
existing native export provider and analysis modules; it does NOT re-implement
capture orchestration (run_performance_capture / the frozen timing-capture
toolset own that) and does NOT touch the frozen adapter's contract.

It is read-only with respect to the editor: it only drives UnrealInsights.exe
(offline) and writes derived artifacts under the output directory.
"""
from __future__ import annotations

import argparse
import os
import sys

_DIR = os.path.dirname(os.path.abspath(__file__))

import unreal_insights_native_export_provider as native_export
import gpu_pass_cost_analysis as pass_analysis


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Stage21.4A unified GPU timing analysis")
    parser.add_argument("--trace", required=True, help="path to the .utrace source")
    parser.add_argument("--output", required=True, help="output directory for derived artifacts")
    parser.add_argument("--exe", default=None, help="UnrealInsights.exe path (optional)")
    parser.add_argument("--expected-sha256", default=None, help="expected trace SHA256")
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--source-label", default=None)
    args = parser.parse_args(argv)

    # 1. Native export (.utrace -> CSVs).
    manifest = native_export.run_export(
        args.trace,
        args.output,
        exe_path=args.exe,
        expected_sha256=args.expected_sha256,
        timeout_s=args.timeout,
    )
    manifest_path = os.path.join(args.output, "native_export_manifest.json")
    native_export.write_manifest(manifest, manifest_path)

    if manifest["result"] != "ready":
        print("native export failed: %s" % ",".join(manifest["reasonCodes"]))
        return 1

    # 2. GPU pass cost analysis (export directory -> ranking).
    label = args.source_label or os.path.basename(os.path.dirname(os.path.dirname(args.trace)))
    artifact = pass_analysis.analyze(args.output, manifest["trace"]["sha256"], label)
    ranking_path = os.path.join(args.output, "gpu_pass_cost_ranking_v2.json")
    with open(ranking_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write((
            __import__("json").dumps(artifact, indent=2, ensure_ascii=False) + "\n"
        ))

    print("unified GPU timing analysis complete")
    print("  trace sha256: %s" % manifest["trace"]["sha256"])
    print("  quality: %s" % __import__("json").dumps(artifact["quality"]))
    print("  top families (peak per-frame inclusive ms):")
    for fam in artifact["keyPassFamilies"][:8]:
        print("    %-24s %s" % (fam["family"], fam["peakPerFrameInclMs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
