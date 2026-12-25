#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TARenderCaptureToolset.generated.h"


/**
 * Stage 16.3.1 - RenderDoc Capture Primitive Contract (attempt-bound).
 *
 * The toolset identity is the UCLASS path
 * TAAgentTools.UTARenderCaptureToolset (registered through
 * UToolsetRegistry::RegisterToolsetClass). The primitive is
 * attempt-bound and fail-closed:
 *
 *   - CaptureRenderDocFrame takes ONLY a captureAttemptId. The output
 *     path is DERIVED, never caller-chosen:
 *       <ProjectRoot>/Saved/TAAgent/Captures/<captureAttemptId>/
 *           renderdoc/renderdoc_<captureAttemptId>.rdc
 *     (the engine RenderDoc plugin honors the absolute DestFileName,
 *     so this canonical rule is what the real API produces).
 *   - The attempt id must match the strict grammar
 *     ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ over the FULL string
 *     (the frozen 16.1 regex quirk is intentionally NOT inherited).
 *   - Ownership is a single static record guarded by a critical
 *     section: cross-attempt requests are refused while a pending
 *     capture is owned, attempt reuse is fail-closed (one attempt ->
 *     at most one RenderDoc raw identity), and an existing file at the
 *     canonical output path is never overwritten or deleted.
 *   - Before issuing, the output directory is created and its PHYSICAL
 *     path is resolved (Windows GetFinalPathNameByHandleW); the
 *     physical lineage must be exactly
 *     relpath(phys renderdoc dir, phys Captures root) ==
 *     "<captureAttemptId>/renderdoc". Any resolution failure, junction
 *     escape or sibling redirect fails closed BEFORE the capture.
 *   - Command issued != capture complete: the engine API is a void,
 *     asynchronous call and its internal queue/pending state is NOT
 *     publicly queryable. bCaptureComplete becomes true ONLY when
 *     GetRenderDocCaptureStatus observes the exact owned output path
 *     on disk. 16.3.1a1 closure: completion is DERIVED from disk
 *     truth at query time (no latch), so complete <=> bExists holds
 *     inside the owned state. The engine's global capture-active
 *     state stays unknown and is reported as
 *     bEngineGlobalCaptureActiveUnknown (never faked as false).
 *   - 16.3.1a2 handoff + attempt-history closure: the single
 *     ownership record represents ONLY the current pending owner. At
 *     the FIRST Status observation of the exact owned output path the
 *     attempt completes and the pending-owner slot is RELEASED - a
 *     completed attempt never blocks a different future attempt.
 *     Releasing the slot is NOT forgetting the attempt: every issued
 *     captureAttemptId is tombstoned in-process (permanent reuse
 *     fail-closure, independent of file existence) and completed
 *     attempts keep their canonical paths for honest historical
 *     Status queries.
 *   - GetRenderDocCaptureStatus is a PURE query: it stats exactly the
 *     canonical path and reads the ownership record. It never triggers
 *     a capture, never saves/opens/replays/moves/deletes anything,
 *     never scans directories and never advances the engine.
 *
 * FramePolicy / frame_range / duration_window, file-ready stability,
 * hashing and same-capture proofs are explicitly OUT of scope here
 * (16.3.2 / 16.4). The primitive captures one graphics frame; it makes
 * no claim that this frame equals the CSV/Insights common-anchor frame.
 */
USTRUCT(BlueprintType)
struct FTARenderCaptureResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCaptureIssued = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCapturePending = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCaptureComplete = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedByThisAttempt = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString RequestedOutputPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ActualOutputPath;

    /**
     * Always true: the engine RenderDoc plugin exposes no public query
     * for its internal capture queue (bCaptureInProgress/bPendingCapture
     * are private), so an externally-active capture can neither be
     * confirmed nor excluded. Reported instead of faking
     * "no preexisting capture".
     */
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bEngineGlobalCaptureActiveUnknown = true;
};


USTRUCT(BlueprintType)
struct FTARenderCaptureStatus
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCaptureIssued = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCapturePending = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCaptureComplete = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedByThisAttempt = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString RequestedOutputPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ActualOutputPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bEngineGlobalCaptureActiveUnknown = true;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bExists = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 FileSizeBytes = 0;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTARenderCaptureToolset
    : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    /**
     * Issues a single-frame RenderDoc capture bound to the exact
     * captureAttemptId (Stage 16.3.1 attempt-bound primitive).
     *
     * @param CaptureAttemptId
     * Exact attempt identity, grammar
     * ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ (full string, ASCII).
     * The output path is derived, never caller-chosen:
     * <ProjectRoot>/Saved/TAAgent/Captures/<captureAttemptId>/
     *     renderdoc/renderdoc_<captureAttemptId>.rdc
     *
     * Fail-closed refusals (bSuccess == false, zero side effects):
     * invalid attempt id, non-game thread, plugin unavailable, another
     * attempt owns a pending capture, attempt reuse, an existing file
     * at the canonical output path, and physical-path lineage failures
     * (junction/symlink escape or resolution error).
     *
     * On success bCaptureIssued == true and bCapturePending == true;
     * bCaptureComplete stays false - command issued is NOT capture
     * complete (the engine API is void and asynchronous). 16.3.1a1
     * closure: a successful issue always establishes ownership
     * (bOwnedByThisAttempt == true, OwnerAttemptId == the requested
     * attempt, both paths the exact canonical path), and a refusal
     * never claims ownership nor carries capture-state flags.
     * 16.3.1a2 closure: attempt reuse is refused permanently via the
     * in-process issued-attempt tombstone (independent of file
     * existence); a completed attempt has released the pending-owner
     * slot and therefore never blocks a different future attempt.
     */
    UFUNCTION(
        BlueprintCallable,
        Category = "TA Agent|RenderDoc",
        meta = (AICallable)
    )
    static FTARenderCaptureResult CaptureRenderDocFrame(
        const FString& CaptureAttemptId
    );


    /**
     * Pure query for the attempt-bound RenderDoc primitive.
     *
     * Stats exactly the canonical output path (never a directory
     * search) and reads the static ownership record. No capture,
     * save/open/replay/move/delete, camera change or PIE advance.
     * A preexisting file with no ownership record is reported as
     * preexisting and is never claimed, overwritten or stopped.
     *
     * Completion semantics (16.3.1a1): bCaptureComplete iff the
     * exact owned output path exists on disk (derived at query time,
     * no latch; the engine plugin moves the capture into place with a
     * rename). 16.3.1a2: the FIRST observation of the exact owned
     * output path releases the pending-owner slot and moves the
     * attempt into the completed history; later Status queries on a
     * released (historical) attempt still report its issued/completed
     * truth with its canonical paths and are never degraded to
     * preexisting/unknown. File-ready stability/hash proof is 16.3.2;
     * frame-identity proof is 16.4.
     */
    UFUNCTION(
        BlueprintCallable,
        Category = "TA Agent|RenderDoc",
        meta = (AICallable)
    )
    static FTARenderCaptureStatus GetRenderDocCaptureStatus(
        const FString& CaptureAttemptId
    );
};
