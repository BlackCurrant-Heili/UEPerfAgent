#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TATimingCaptureToolset.generated.h"


// 16.2.2.2a timing capture source state (spec section 十九).
//
// Exact fixed schema: every field is always present in the serialized
// result. Fields that do not apply to a source are "" / false — never
// omitted (no optional schema drift).
//
// Ownership semantics (spec section 六):
//   bGlobalActive   = engine truth (FCsvProfiler::IsCapturing() /
//                     FTraceAuxiliary::IsConnected()).
//   bOwnedActive    = engine active AND owned by this toolset AND the
//                     capture was started (not stopped) by it.
//   bPreexistingActive = engine active but NOT owned by this toolset.
// The 16.2.2.2b provider must map "active" to bOwnedActive — never to
// bGlobalActive — or a cleanup would stop somebody else's capture.
USTRUCT(BlueprintType)
struct FTATimingCaptureSourceState
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString SourceType;      // "csv_profiler" | "unreal_insights"

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bGlobalActive = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedActive = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bPreexistingActive = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bAlreadyOwned = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bStartIssued = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bStopIssued = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bWritePending = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bWriteComplete = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString RequestedOutputPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ActualOutputPath;  // engine-reported (machine fact)

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;    // "" = nobody owns

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedByThisAttempt = false;

    // Insights only; "" for CSV.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString TraceChannels;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ConnectionType;    // "File"/"Network"/"Relay"/"None"/"" (n/a)
};


// Status result (spec section 二十): pure query — it never starts or
// stops any capture and has zero profiler side effects.
USTRUCT(BlueprintType)
struct FTATimingCaptureStatus
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    // Read from the engine's GFrameCounter (spec section 二十一);
    // never a self-accumulated fake counter. Stored as int64 (the only
    // blueprint-compatible wide integer); the cast from uint64 GFrameCounter
    // is exact for any real frame number (< 2^63).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 EngineFrameNumber = 0;

    // CSV_PROFILER is the official engine compile capability guard
    // (spec section 三十). FTraceAuxiliary has no compile guard.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bCsvCapabilityAvailable = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bInsightsCapabilityAvailable = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTATimingCaptureSourceState Csv;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTATimingCaptureSourceState Insights;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTATimingCaptureToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    // LOCKED argument schema (spec section 四): every tool takes exactly
    //     {"captureAttemptId": "<exact attempt id>"}
    // and nothing else. framePolicy / duration / frame count / arbitrary
    // output path / arbitrary channels are NOT exposed this round
    // (they belong to 16.2.2.2b).
    //
    // Attempt id contract (spec section 五): first char [A-Za-z0-9],
    // remaining chars [A-Za-z0-9._-], total length 1..128 — identical
    // to the frozen 16.1 attempt contract. An invalid attempt id yields
    // bSuccess=false and produces NO profiler side effect of any kind.
    //
    // Ownership rules (spec sections 六/九/十/十一):
    //   - same attempt, already owned active -> idempotent success,
    //     bAlreadyOwned=true, no second BeginCapture / Trace Start;
    //   - stop by a non-owner attempt -> REFUSED, the capture stays
    //     active for its owner;
    //   - a completed attempt id (start + stop done) may never start a
    //     new capture -> refused with attempt_already_used;
    //   - pre-existing engine activity (CSV IsCapturing() or trace
    //     IsConnected() not owned by this toolset) -> REFUSED and the
    //     existing capture is NEVER stopped by this toolset.

    UFUNCTION(BlueprintCallable, Category="TA Agent|Timing", meta=(AICallable))
    static FTATimingCaptureStatus GetTimingCaptureStatus(
        const FString& CaptureAttemptId);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Timing", meta=(AICallable))
    static FTATimingCaptureSourceState StartCsvTimingCapture(
        const FString& CaptureAttemptId);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Timing", meta=(AICallable))
    static FTATimingCaptureSourceState StopCsvTimingCapture(
        const FString& CaptureAttemptId);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Timing", meta=(AICallable))
    static FTATimingCaptureSourceState StartInsightsTimingCapture(
        const FString& CaptureAttemptId);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Timing", meta=(AICallable))
    static FTATimingCaptureSourceState StopInsightsTimingCapture(
        const FString& CaptureAttemptId);

    // Module shutdown cleanup (spec section 二十三): best-effort stop of
    // TAAgent-owned captures only. External / pre-existing captures are
    // never touched. Called by FTAAgentToolsModule::ShutdownModule()
    // before the registry unregister.
    static void ShutdownOwnedCaptures();
};
