#include "TATimingCaptureToolset.h"

#include "CoreGlobals.h"
#include "HAL/FileManager.h"
#include "Misc/Paths.h"

#include "ProfilingDebugging/TraceAuxiliary.h"

#if CSV_PROFILER
#include "ProfilingDebugging/CsvProfiler.h"
#endif


// ============================================================================
// 16.2.2.2a — UE timing capture primitives (CSV / Unreal Insights).
//
// Implementation authority: the machine's actual engine source
// (UE 5.8.1 source build at F:/Unreal5.8.1Code/UnrealEngine-release).
//
// Recorded machine facts this implementation relies on:
//
// CSV (CsvProfiler.cpp / CsvProfiler.h, #if CSV_PROFILER):
//   - BeginCapture is frame-boundary QUEUED: it enqueues a start command
//     processed at the next end-frame tick. IsCapturing() does NOT turn
//     true synchronously inside BeginCapture.
//   - BeginCaptureInternal appends TEXT("/") to the destination folder
//     itself and applies FPaths::SetExtension (".csv" / ".csv.gz"
//     depending on the csv.CompressionMode CVar). The caller must pass a
//     bare folder + extension-less filename.
//   - EndCapture() returns {} when IsCapturing() is false (the stop is
//     NOT queued then); otherwise it returns a TSharedFuture<FString>
//     that resolves — on the processing thread — with the final written
//     csv filename (CurrentCommand.Completion->SetValue(OutputFilename)).
//   - IsCapturing()/IsWritingFile() are game-thread-only (check()).
//
// Insights (TraceAuxiliary.cpp / TraceAuxiliary.h):
//   - Start(EConnectionType, Target, Channels, Options, LogCategory) is
//     synchronous; it returns the Connect() result. "If a connection is
//     already active this call does nothing" — hence the mandatory
//     IsConnected() pre-check (spec section 十六).
//   - Stop() returns false when there is no connection; on success it
//     broadcasts OnTraceStopped(TraceType, TraceDest) SYNCHRONOUSLY ON
//     THE CALLING THREAD. Our delegate handlers therefore only try-lock
//     the ownership mutex — blocking would deadlock while a tool holds
//     the lock during its own Stop() call.
//
// All tools run on the game thread (FCsvProfiler API check()s it); this
// matches the ToolsetRegistry MCP dispatch used by the existing
// toolsets.
//
// 16.2.2.2a1 ownership semantics (authoritative here; the header field
// set is unchanged):
//   bOwnedActive = engine global active AND this attempt is the TAAgent
//     owner AND start was issued. bStopIssued is a COMMAND fact, not
//     active truth: a stop issued while the engine is still active
//     keeps bOwnedActive == true until the engine really deactivates.
//   bPreexistingActive = engine global active AND NO TAAgent owner for
//     this source (OwnerAttemptId empty). A DIFFERENT TAAgent attempt
//     owning the source is cross-attempt TAAgent ownership, not
//     pre-existing.
// ============================================================================

namespace TATimingCapturePrivate
{
    // --------------------------------------------------------------
    // Static source-specific ownership state (spec section 七).
    // Never expose the write future or any internal pointer through a
    // tool result — results only carry the fixed
    // FTATimingCaptureSourceState schema.
    // --------------------------------------------------------------

    struct FOwnershipState
    {
        FString OwnerAttemptId;          // "" = nobody owns this source
        bool bStartIssued = false;
        bool bStopIssued = false;
        FString RequestedOutputPath;
        FString ActualOutputPath;        // engine-reported machine fact
        TSet<FString> UsedAttemptIds;    // completed start+stop cycles
    };

    // A completed attempt's final output path is kept so Status can
    // still report bWriteComplete for the current attempt after the
    // owner slot is released.
    struct FCompletionRecord
    {
        FString AttemptId;
        FString ActualOutputPath;
    };

    FOwnershipState GCsvOwnership;
    FOwnershipState GInsightsOwnership;

    FCompletionRecord GCsvLastCompletion;
    FCompletionRecord GInsightsLastCompletion;

    // CSV async write future (spec sections 十三/十四): EndCapture()
    // returns it; it resolves with the written csv filename. 16.2.2.2a
    // never blocks on it — Status only checks IsReady().
    TSharedFuture<FString> GCsvWriteFuture;

    // TraceAuxiliary delegates may fire from the trace worker thread;
    // all ownership state reads/writes go through this mutex.
    FCriticalSection GOwnershipCS;

    bool GInsightsDelegatesBound = false;  // guarded by GOwnershipCS

    // --------------------------------------------------------------
    // Attempt validation (spec section 五) — identical contract to the
    // frozen 16.1 attempt id: first char [A-Za-z0-9], remaining chars
    // [A-Za-z0-9._-], length 1..128.
    //
    // The contract is LITERAL ASCII: FChar::IsAlnum is unicode-aware
    // and would accept é, İ, CJK or fullwidth digits — explicitly NOT
    // wanted. Only explicit ASCII ranges are used (16.2.2.2a1).
    // --------------------------------------------------------------

    bool IsAsciiAlnum(TCHAR C)
    {
        return
            (C >= TEXT('A') && C <= TEXT('Z')) ||
            (C >= TEXT('a') && C <= TEXT('z')) ||
            (C >= TEXT('0') && C <= TEXT('9'));
    }

    bool IsValidAttemptId(const FString& Id)
    {
        if (Id.Len() < 1 || Id.Len() > 128)
        {
            return false;
        }

        if (!IsAsciiAlnum(Id[0]))
        {
            return false;
        }

        for (int32 Index = 1; Index < Id.Len(); ++Index)
        {
            const TCHAR Char = Id[Index];
            if (!IsAsciiAlnum(Char)
                && Char != TEXT('.') && Char != TEXT('_') && Char != TEXT('-'))
            {
                return false;
            }
        }

        return true;
    }

    // --------------------------------------------------------------
    // Canonical raw destinations (spec section 十二):
    //   <ProjectSaved>/TAAgent/Captures/<attemptId>/csv/
    //       -> csv_profiler.csv  (extension applied by the engine)
    //   <ProjectSaved>/TAAgent/Captures/<attemptId>/insights/
    //       -> unreal_insights.utrace
    // Only these directories are ever created/scanned; nothing else.
    // --------------------------------------------------------------

    FString GetCanonicalCsvDirectory(const FString& AttemptId)
    {
        return FPaths::Combine(
            FPaths::ProjectSavedDir(),
            TEXT("TAAgent"), TEXT("Captures"), AttemptId, TEXT("csv"));
    }

    FString GetCanonicalInsightsDirectory(const FString& AttemptId)
    {
        return FPaths::Combine(
            FPaths::ProjectSavedDir(),
            TEXT("TAAgent"), TEXT("Captures"), AttemptId, TEXT("insights"));
    }

    FString GetCanonicalUtracePath(const FString& AttemptId)
    {
        return FPaths::Combine(
            GetCanonicalInsightsDirectory(AttemptId),
            TEXT("unreal_insights.utrace"));
    }

    FString ConnectionTypeToString(FTraceAuxiliary::EConnectionType Type)
    {
        switch (Type)
        {
        case FTraceAuxiliary::EConnectionType::File:          return TEXT("File");
        case FTraceAuxiliary::EConnectionType::Network:       return TEXT("Network");
        case FTraceAuxiliary::EConnectionType::Relay:         return TEXT("Relay");
        case FTraceAuxiliary::EConnectionType::SecureNetwork: return TEXT("SecureNetwork");
        default:                                              return TEXT("None");
        }
    }

    // --------------------------------------------------------------
    // Completion refresh — internal bookkeeping only, no profiler side
    // effects. Callers must hold GOwnershipCS.
    // --------------------------------------------------------------

    void RefreshCsvCompletionLocked()
    {
        if (GCsvOwnership.OwnerAttemptId.IsEmpty() || !GCsvOwnership.bStopIssued)
        {
            return;
        }

        // 16.2.2.2a never blocks on the write future; the write phase is
        // only observed through IsReady().
        if (GCsvWriteFuture.IsValid() && GCsvWriteFuture.IsReady())
        {
            const FString WrittenFile = GCsvWriteFuture.Get();
            if (!WrittenFile.IsEmpty())
            {
                GCsvOwnership.ActualOutputPath = WrittenFile;
            }

            GCsvLastCompletion = {
                GCsvOwnership.OwnerAttemptId,
                GCsvOwnership.ActualOutputPath,
            };

            GCsvOwnership.UsedAttemptIds.Add(GCsvOwnership.OwnerAttemptId);
            GCsvOwnership.OwnerAttemptId.Empty();
            GCsvOwnership.bStartIssued = false;
            GCsvOwnership.bStopIssued = false;
            GCsvOwnership.RequestedOutputPath.Empty();
            GCsvOwnership.ActualOutputPath.Empty();
        }
    }

    void RefreshInsightsCompletionLocked()
    {
        if (GInsightsOwnership.OwnerAttemptId.IsEmpty()
            || !GInsightsOwnership.bStopIssued)
        {
            return;
        }

        // The Stop tool records completion synchronously when the trace
        // has disconnected; this refresh covers the case where the trace
        // was still connected when Stop() returned (spec section 十七:
        // never lie about inactive) and disconnected moments later.
        if (!FTraceAuxiliary::IsConnected())
        {
            GInsightsLastCompletion = {
                GInsightsOwnership.OwnerAttemptId,
                GInsightsOwnership.ActualOutputPath,
            };

            GInsightsOwnership.UsedAttemptIds.Add(
                GInsightsOwnership.OwnerAttemptId);
            GInsightsOwnership.OwnerAttemptId.Empty();
            GInsightsOwnership.bStartIssued = false;
            GInsightsOwnership.bStopIssued = false;
            GInsightsOwnership.RequestedOutputPath.Empty();
            GInsightsOwnership.ActualOutputPath.Empty();
        }
    }

    // --------------------------------------------------------------
    // TraceAuxiliary delegate handlers (spec section 十八): prefer the
    // UE-reported TraceDestination. The delegates broadcast
    // synchronously on the thread that called Start()/Stop() — which is
    // our own tool call while it holds GOwnershipCS. Blocking here would
    // deadlock, so the handlers only try-lock; when the lock is busy the
    // tool path records the destination itself.
    // --------------------------------------------------------------

    void OnTraceStartedCallback(
        FTraceAuxiliary::EConnectionType /*Type*/,
        const FString& Destination)
    {
        if (!GOwnershipCS.TryLock())
        {
            return;
        }

        if (!GInsightsOwnership.OwnerAttemptId.IsEmpty()
            && GInsightsOwnership.bStartIssued
            && !GInsightsOwnership.bStopIssued)
        {
            GInsightsOwnership.ActualOutputPath = Destination;
        }

        GOwnershipCS.Unlock();
    }

    void OnTraceStoppedCallback(
        FTraceAuxiliary::EConnectionType /*Type*/,
        const FString& Destination)
    {
        if (!GOwnershipCS.TryLock())
        {
            return;
        }

        if (!GInsightsOwnership.OwnerAttemptId.IsEmpty()
            && GInsightsOwnership.bStartIssued
            && GInsightsOwnership.bStopIssued)
        {
            // Machine fact of the final destination (spec section 十八).
            GInsightsOwnership.ActualOutputPath = Destination;
        }

        GOwnershipCS.Unlock();
    }

    // Callers must hold GOwnershipCS.
    void EnsureInsightsDelegateBindingLocked()
    {
        if (!GInsightsDelegatesBound)
        {
            GInsightsDelegatesBound = true;
            FTraceAuxiliary::OnTraceStarted.AddStatic(
                &TATimingCapturePrivate::OnTraceStartedCallback);
            FTraceAuxiliary::OnTraceStopped.AddStatic(
                &TATimingCapturePrivate::OnTraceStoppedCallback);
        }
    }

    // --------------------------------------------------------------
    // Source state snapshots. Callers must hold GOwnershipCS.
    // --------------------------------------------------------------

    FTATimingCaptureSourceState MakeCsvStateSnapshot(
        const FString& AttemptId, bool bOperationSuccess, const FString& Message)
    {
        FTATimingCaptureSourceState State;
        State.SourceType = TEXT("csv_profiler");
        State.CaptureAttemptId = AttemptId;
        State.bSuccess = bOperationSuccess;
        State.Message = Message;

#if CSV_PROFILER
        State.bGlobalActive = FCsvProfiler::Get()->IsCapturing();
        State.OwnerAttemptId = GCsvOwnership.OwnerAttemptId;
        State.bOwnedByThisAttempt = GCsvOwnership.OwnerAttemptId == AttemptId;
        State.bStartIssued = GCsvOwnership.bStartIssued;
        State.bStopIssued = GCsvOwnership.bStopIssued;
        // Owned-active truth (16.2.2.2a1 section 1): bStopIssued is a
        // command fact, not active truth. ownedActive stays true while
        // the engine is still capturing — even after the stop was
        // issued — and only turns false when IsCapturing() does.
        State.bOwnedActive = State.bGlobalActive
            && State.bOwnedByThisAttempt
            && GCsvOwnership.bStartIssued;
        // Preexisting (16.2.2.2a1 section 3): engine active AND NO
        // TAAgent owner for this source. A DIFFERENT TAAgent attempt
        // owning the source is cross-attempt TAAgent ownership, not
        // pre-existing.
        State.bPreexistingActive = State.bGlobalActive
            && GCsvOwnership.OwnerAttemptId.IsEmpty();
        State.RequestedOutputPath = GCsvOwnership.RequestedOutputPath;

        if (GCsvLastCompletion.AttemptId == AttemptId)
        {
            State.bWriteComplete = true;
            State.ActualOutputPath = GCsvLastCompletion.ActualOutputPath;
        }
        else
        {
            State.bWritePending = GCsvOwnership.bStopIssued
                && GCsvWriteFuture.IsValid()
                && !GCsvWriteFuture.IsReady();
            State.ActualOutputPath = GCsvOwnership.ActualOutputPath;

            // Engine-reported path while the capture is still alive.
            if (State.ActualOutputPath.IsEmpty() && State.bGlobalActive)
            {
                State.ActualOutputPath =
                    FCsvProfiler::Get()->GetOutputFilename();
            }

            if (State.bStopIssued
                && GCsvWriteFuture.IsValid()
                && GCsvWriteFuture.IsReady())
            {
                const FString WrittenFile = GCsvWriteFuture.Get();
                if (!WrittenFile.IsEmpty())
                {
                    State.ActualOutputPath = WrittenFile;
                }
                State.bWriteComplete = true;
                State.bWritePending = false;
            }
        }
#else
        State.bSuccess = false;
        State.Message =
            TEXT("CSV_PROFILER capability unavailable in this build.");
#endif

        return State;
    }

    FTATimingCaptureSourceState MakeInsightsStateSnapshot(
        const FString& AttemptId, bool bOperationSuccess, const FString& Message)
    {
        FTATimingCaptureSourceState State;
        State.SourceType = TEXT("unreal_insights");
        State.CaptureAttemptId = AttemptId;
        State.bSuccess = bOperationSuccess;
        State.Message = Message;

        State.bGlobalActive = FTraceAuxiliary::IsConnected();
        State.OwnerAttemptId = GInsightsOwnership.OwnerAttemptId;
        State.bOwnedByThisAttempt = GInsightsOwnership.OwnerAttemptId == AttemptId;
        State.bStartIssued = GInsightsOwnership.bStartIssued;
        State.bStopIssued = GInsightsOwnership.bStopIssued;
        // Owned-active truth (16.2.2.2a1 section 1): bStopIssued is a
        // command fact, not active truth. ownedActive stays true while
        // the trace is still connected — even after the stop was
        // issued — and only turns false when the connection closes.
        State.bOwnedActive = State.bGlobalActive
            && State.bOwnedByThisAttempt
            && GInsightsOwnership.bStartIssued;
        // Preexisting (16.2.2.2a1 section 3): engine active AND NO
        // TAAgent owner for this source. A DIFFERENT TAAgent attempt
        // owning the source is cross-attempt TAAgent ownership, not
        // pre-existing.
        State.bPreexistingActive = State.bGlobalActive
            && GInsightsOwnership.OwnerAttemptId.IsEmpty();
        State.RequestedOutputPath = GInsightsOwnership.RequestedOutputPath;
        State.TraceChannels =
            State.bOwnedByThisAttempt ? TEXT("cpu,frame,gpu,stats") : TEXT("");
        State.ConnectionType =
            ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());

        if (GInsightsLastCompletion.AttemptId == AttemptId)
        {
            State.bWriteComplete = true;
            State.ActualOutputPath = GInsightsLastCompletion.ActualOutputPath;
        }
        else
        {
            // The .utrace has no async write phase like the CSV.
            State.bWritePending = false;
            State.ActualOutputPath = GInsightsOwnership.ActualOutputPath;
            if (State.ActualOutputPath.IsEmpty() && State.bGlobalActive)
            {
                State.ActualOutputPath =
                    FTraceAuxiliary::GetTraceDestinationString();
            }
        }

        return State;
    }
}


// ============================================================================
// Status — pure query, zero profiler side effects (spec section 二十).
// ============================================================================

FTATimingCaptureStatus UTATimingCaptureToolset::GetTimingCaptureStatus(
    const FString& CaptureAttemptId)
{
    using namespace TATimingCapturePrivate;

    FTATimingCaptureStatus Result;
    Result.CaptureAttemptId = CaptureAttemptId;
    Result.EngineFrameNumber = static_cast<int64>(GFrameCounter);
    Result.bCsvCapabilityAvailable =
#if CSV_PROFILER
        true;
#else
        false;
#endif
    // FTraceAuxiliary has no compile capability guard in this engine.
    Result.bInsightsCapabilityAvailable = true;

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.Message =
            TEXT("invalid captureAttemptId: must match "
                 "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$");
        return Result;
    }

    FScopeLock Lock(&GOwnershipCS);
    EnsureInsightsDelegateBindingLocked();
    RefreshCsvCompletionLocked();
    RefreshInsightsCompletionLocked();

    Result.Csv = MakeCsvStateSnapshot(CaptureAttemptId, true, TEXT("ok"));
    Result.Insights =
        MakeInsightsStateSnapshot(CaptureAttemptId, true, TEXT("ok"));

    Result.bSuccess = true;
    Result.Message = TEXT("ok");
    return Result;
}


// ============================================================================
// CSV Start (spec section 十三).
// ============================================================================

FTATimingCaptureSourceState UTATimingCaptureToolset::StartCsvTimingCapture(
    const FString& CaptureAttemptId)
{
    using namespace TATimingCapturePrivate;

    FTATimingCaptureSourceState Result;
    Result.SourceType = TEXT("csv_profiler");
    Result.CaptureAttemptId = CaptureAttemptId;

#if !CSV_PROFILER
    Result.Message = TEXT("CSV_PROFILER capability unavailable in this build.");
    return Result;
#else
    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.Message =
            TEXT("invalid captureAttemptId: must match "
                 "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$");
        return Result;
    }

    FScopeLock Lock(&GOwnershipCS);
    RefreshCsvCompletionLocked();

    if (GCsvOwnership.UsedAttemptIds.Contains(CaptureAttemptId))
    {
        Result.Message =
            TEXT("attempt_already_used: this attempt id already completed a "
                 "csv capture; reuse is refused.");
        return Result;
    }

    if (!GCsvOwnership.OwnerAttemptId.IsEmpty()
        && GCsvOwnership.OwnerAttemptId != CaptureAttemptId)
    {
        Result.Message =
            TEXT("csv capture source is owned by another attempt; refused.");
        return Result;
    }

    // Same attempt already owned and not stopped -> idempotent success
    // (spec section 九): never issue a second BeginCapture.
    if (GCsvOwnership.OwnerAttemptId == CaptureAttemptId
        && GCsvOwnership.bStartIssued
        && !GCsvOwnership.bStopIssued)
    {
        Result.bSuccess = true;
        Result.bAlreadyOwned = true;
        Result.bStartIssued = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.bOwnedByThisAttempt = true;
        Result.bGlobalActive = FCsvProfiler::Get()->IsCapturing();
        Result.bOwnedActive = Result.bGlobalActive
            && Result.bOwnedByThisAttempt
            && Result.bStartIssued;
        Result.RequestedOutputPath = GCsvOwnership.RequestedOutputPath;
        Result.ActualOutputPath = Result.bGlobalActive
            ? FCsvProfiler::Get()->GetOutputFilename() : FString();
        Result.Message =
            TEXT("csv capture already owned by this attempt; no new "
                 "capture started.");
        return Result;
    }

    if (GCsvOwnership.OwnerAttemptId == CaptureAttemptId
        && GCsvOwnership.bStopIssued)
    {
        Result.Message =
            TEXT("csv capture stop pending for this attempt; restart "
                 "refused.");
        return Result;
    }

    // Pre-existing capture check (spec section 八): globally active but
    // not owned by this toolset -> REFUSE. The existing capture is
    // NEVER EndCapture()'d.
    if (FCsvProfiler::Get()->IsCapturing())
    {
        Result.bGlobalActive = true;
        Result.bPreexistingActive = Result.bGlobalActive
            && GCsvOwnership.OwnerAttemptId.IsEmpty();
        Result.Message =
            TEXT("csv profiler already active outside TAAgent ownership; "
                 "refused, existing capture untouched.");
        return Result;
    }

    // Canonical destination (spec section 十二).
    const FString CsvDir = GetCanonicalCsvDirectory(CaptureAttemptId);
    IFileManager::Get().MakeDirectory(*CsvDir, /*Tree=*/true);

    // BeginCapture is queued to the frame boundary; it does NOT become
    // active synchronously (machine fact, CsvProfiler.cpp). Never fake
    // immediate active state: bStartIssued and bGlobalActive are two
    // different facts.
    FCsvProfiler::Get()->BeginCapture(
        /*InNumFramesToCapture=*/-1,
        CsvDir,
        TEXT("csv_profiler"),
        ECsvProfilerFlags::None);

    GCsvOwnership.OwnerAttemptId = CaptureAttemptId;
    GCsvOwnership.bStartIssued = true;
    GCsvOwnership.bStopIssued = false;
    GCsvOwnership.RequestedOutputPath =
        FPaths::Combine(CsvDir, TEXT("csv_profiler.csv"));
    GCsvOwnership.ActualOutputPath.Empty();

    Result.bSuccess = true;
    Result.bStartIssued = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    Result.bOwnedByThisAttempt = true;
    Result.bGlobalActive = FCsvProfiler::Get()->IsCapturing();
    Result.bOwnedActive = Result.bGlobalActive
        && Result.bOwnedByThisAttempt
        && Result.bStartIssued;
    Result.RequestedOutputPath = GCsvOwnership.RequestedOutputPath;
    Result.ActualOutputPath = Result.bGlobalActive
        ? FCsvProfiler::Get()->GetOutputFilename() : FString();
    Result.Message = Result.bGlobalActive
        ? TEXT("csv capture start issued and active.")
        : TEXT("csv capture start issued; becomes active at the next "
               "frame boundary.");
    return Result;
#endif
}


// ============================================================================
// CSV Stop (spec sections 十三/十四).
// ============================================================================

FTATimingCaptureSourceState UTATimingCaptureToolset::StopCsvTimingCapture(
    const FString& CaptureAttemptId)
{
    using namespace TATimingCapturePrivate;

    FTATimingCaptureSourceState Result;
    Result.SourceType = TEXT("csv_profiler");
    Result.CaptureAttemptId = CaptureAttemptId;

#if !CSV_PROFILER
    Result.Message = TEXT("CSV_PROFILER capability unavailable in this build.");
    return Result;
#else
    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.Message =
            TEXT("invalid captureAttemptId: must match "
                 "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$");
        return Result;
    }

    FScopeLock Lock(&GOwnershipCS);
    RefreshCsvCompletionLocked();

    if (GCsvOwnership.UsedAttemptIds.Contains(CaptureAttemptId))
    {
        Result.Message =
            TEXT("attempt_already_used: this attempt id already completed a "
                 "csv capture; reuse is refused.");
        return Result;
    }

    // Cross-attempt isolation (spec section 十): only the exact owner
    // may stop. Somebody else's capture is NEVER EndCapture()'d.
    if (GCsvOwnership.OwnerAttemptId != CaptureAttemptId)
    {
        Result.bGlobalActive = FCsvProfiler::Get()->IsCapturing();
        // Same classification as Status (16.2.2.2a1 section 3):
        // pre-existing only when NO TAAgent attempt owns the source.
        // A different TAAgent owner -> cross-attempt, not pre-existing,
        // and never stopped.
        Result.bPreexistingActive = Result.bGlobalActive
            && GCsvOwnership.OwnerAttemptId.IsEmpty();
        Result.OwnerAttemptId = GCsvOwnership.OwnerAttemptId;
        Result.Message =
            TEXT("stop refused: this attempt is not the owner of the csv "
                 "capture source; existing capture untouched.");
        return Result;
    }

    if (!GCsvOwnership.bStartIssued)
    {
        Result.Message =
            TEXT("stop refused: no csv capture was started by this attempt.");
        return Result;
    }

    if (GCsvOwnership.bStopIssued)
    {
        // Idempotent: never call EndCapture() twice for one capture.
        return MakeCsvStateSnapshot(
            CaptureAttemptId, true,
            TEXT("csv capture stop already issued; write completion is "
                 "pending."));
    }

    // Machine fact: when the start command is still queued at the frame
    // boundary (or the capture never started), EndCapture() returns an
    // empty future and does NOT queue a stop. Fail closed instead of
    // pretending the stop happened — the caller must wait for
    // ownedActive and retry.
    TSharedFuture<FString> Future = FCsvProfiler::Get()->EndCapture();
    if (!Future.IsValid())
    {
        Result.bSuccess = false;
        Result.bStartIssued = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.bOwnedByThisAttempt = true;
        Result.bGlobalActive = FCsvProfiler::Get()->IsCapturing();
        Result.bOwnedActive = Result.bGlobalActive
            && Result.bOwnedByThisAttempt
            && Result.bStartIssued;
        Result.Message =
            TEXT("csv profiler reported no capture in progress; stop was "
                 "not issued. Wait for ownedActive and retry.");
        return Result;
    }

    GCsvWriteFuture = Future;
    GCsvOwnership.bStopIssued = true;

    Result.bSuccess = true;
    Result.bStartIssued = true;
    Result.bStopIssued = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    Result.bOwnedByThisAttempt = true;
    Result.bGlobalActive = FCsvProfiler::Get()->IsCapturing();
    // Stop issued but the engine may still be capturing: ownedActive is
    // ACTIVE TRUTH, not a command fact (16.2.2.2a1 section 1) — it
    // stays true until IsCapturing() actually turns false.
    Result.bOwnedActive = Result.bGlobalActive
        && Result.bOwnedByThisAttempt
        && Result.bStartIssued;
    Result.bWritePending =
        GCsvWriteFuture.IsValid() && !GCsvWriteFuture.IsReady();
    Result.RequestedOutputPath = GCsvOwnership.RequestedOutputPath;
    Result.ActualOutputPath = Result.bGlobalActive
        ? FCsvProfiler::Get()->GetOutputFilename() : FString();
    if (GCsvWriteFuture.IsReady())
    {
        // Engine-reported final filename (machine fact); the write may
        // already have completed. 16.2.2.2a never blocks on it.
        const FString WrittenFile = GCsvWriteFuture.Get();
        if (!WrittenFile.IsEmpty())
        {
            Result.ActualOutputPath = WrittenFile;
        }
        Result.bWriteComplete = true;
        Result.bWritePending = false;
    }
    Result.Message =
        TEXT("csv capture stop issued; async file write is pending.");
    return Result;
#endif
}


// ============================================================================
// Insights Start (spec section 十五).
// ============================================================================

FTATimingCaptureSourceState UTATimingCaptureToolset::StartInsightsTimingCapture(
    const FString& CaptureAttemptId)
{
    using namespace TATimingCapturePrivate;

    FTATimingCaptureSourceState Result;
    Result.SourceType = TEXT("unreal_insights");
    Result.CaptureAttemptId = CaptureAttemptId;

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.Message =
            TEXT("invalid captureAttemptId: must match "
                 "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$");
        return Result;
    }

    FScopeLock Lock(&GOwnershipCS);
    EnsureInsightsDelegateBindingLocked();
    RefreshInsightsCompletionLocked();

    if (GInsightsOwnership.UsedAttemptIds.Contains(CaptureAttemptId))
    {
        Result.Message =
            TEXT("attempt_already_used: this attempt id already completed an "
                 "insights trace; reuse is refused.");
        return Result;
    }

    if (!GInsightsOwnership.OwnerAttemptId.IsEmpty()
        && GInsightsOwnership.OwnerAttemptId != CaptureAttemptId)
    {
        Result.Message =
            TEXT("insights trace source is owned by another attempt; "
                 "refused.");
        return Result;
    }

    // Same attempt already owned and not stopped -> idempotent success
    // (spec section 九): never issue a second trace Start.
    if (GInsightsOwnership.OwnerAttemptId == CaptureAttemptId
        && GInsightsOwnership.bStartIssued
        && !GInsightsOwnership.bStopIssued)
    {
        Result.bSuccess = true;
        Result.bAlreadyOwned = true;
        Result.bStartIssued = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.bOwnedByThisAttempt = true;
        Result.bGlobalActive = FTraceAuxiliary::IsConnected();
        Result.bOwnedActive = Result.bGlobalActive
            && Result.bOwnedByThisAttempt
            && Result.bStartIssued;
        Result.RequestedOutputPath = GInsightsOwnership.RequestedOutputPath;
        Result.ActualOutputPath = GInsightsOwnership.ActualOutputPath;
        if (Result.ActualOutputPath.IsEmpty() && Result.bGlobalActive)
        {
            Result.ActualOutputPath =
                FTraceAuxiliary::GetTraceDestinationString();
        }
        Result.TraceChannels = TEXT("cpu,frame,gpu,stats");
        Result.ConnectionType =
            ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());
        Result.Message =
            TEXT("insights trace already owned by this attempt; no new "
                 "trace started.");
        return Result;
    }

    if (GInsightsOwnership.OwnerAttemptId == CaptureAttemptId
        && GInsightsOwnership.bStopIssued)
    {
        Result.Message =
            TEXT("insights trace stop pending for this attempt; restart "
                 "refused.");
        return Result;
    }

    // Pre-existing trace check (spec sections 八/十六). The engine
    // documents "Start when a connection is already active does
    // nothing" — the pre-check is mandatory. An external trace is NEVER
    // FTraceAuxiliary::Stop()'d by this toolset.
    if (FTraceAuxiliary::IsConnected())
    {
        Result.bGlobalActive = true;
        Result.bPreexistingActive = Result.bGlobalActive
            && GInsightsOwnership.OwnerAttemptId.IsEmpty();
        Result.ConnectionType =
            ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());
        Result.Message =
            TEXT("unreal trace already connected outside TAAgent ownership; "
                 "refused, existing trace untouched.");
        return Result;
    }

    // Canonical .utrace destination (spec section 十二).
    const FString UtracePath = GetCanonicalUtracePath(CaptureAttemptId);
    IFileManager::Get().MakeDirectory(
        *GetCanonicalInsightsDirectory(CaptureAttemptId), /*Tree=*/true);

    // Fixed file connection + fixed channels (spec section 十五): no
    // caller-controlled channels, no default/null channels.
    const bool bStarted = FTraceAuxiliary::Start(
        FTraceAuxiliary::EConnectionType::File,
        *UtracePath,
        TEXT("cpu,frame,gpu,stats"),
        nullptr);

    const bool bConnected = FTraceAuxiliary::IsConnected();

    if (bStarted && bConnected)
    {
        GInsightsOwnership.OwnerAttemptId = CaptureAttemptId;
        GInsightsOwnership.bStartIssued = true;
        GInsightsOwnership.bStopIssued = false;
        GInsightsOwnership.RequestedOutputPath = UtracePath;
        GInsightsOwnership.ActualOutputPath =
            FTraceAuxiliary::GetTraceDestinationString();

        Result.bSuccess = true;
        Result.bStartIssued = true;
        Result.bGlobalActive = true;
        // Assignment order (16.2.2.2a1 patch): every ownedActive operand
        // must be assigned BEFORE the derivation. Reading bOwnedByThisAttempt
        // after deriving it would report a stale false on a successful
        // start.
        Result.bOwnedByThisAttempt = true;
        Result.bOwnedActive = Result.bGlobalActive
            && Result.bOwnedByThisAttempt
            && Result.bStartIssued;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.RequestedOutputPath = UtracePath;
        Result.ActualOutputPath = GInsightsOwnership.ActualOutputPath;
        Result.TraceChannels = TEXT("cpu,frame,gpu,stats");
        Result.ConnectionType = TEXT("File");
        Result.Message =
            TEXT("unreal insights trace started (file connection).");
        return Result;
    }

    // Fail closed (spec section 15): Start success but not connected,
    // or Start failure — no ownership is recorded in either case.
    Result.bSuccess = false;
    Result.bGlobalActive = bConnected;
    // 16.2.2.2a2 section 3: bConnected=true here means an external
    // trace became active in the race window (the pre-check passed
    // earlier). Classify it with the SAME formula as the pre-check
    // refusal: preexisting = globalActive && no TAAgent owner.
    Result.bPreexistingActive = Result.bGlobalActive
        && GInsightsOwnership.OwnerAttemptId.IsEmpty();
    Result.ConnectionType =
        ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());
    if (Result.bGlobalActive)
    {
        // Machine fact only (no ownership taken): the destination the
        // engine reports for the external trace. It is NEVER Stop()'d.
        Result.ActualOutputPath =
            FTraceAuxiliary::GetTraceDestinationString();
    }
    Result.Message = bStarted
        ? TEXT("trace start did not reach connected state; no ownership "
               "recorded.")
        : TEXT("trace start failed.");
    return Result;
}


// ============================================================================
// Insights Stop (spec section 十七).
// ============================================================================

FTATimingCaptureSourceState UTATimingCaptureToolset::StopInsightsTimingCapture(
    const FString& CaptureAttemptId)
{
    using namespace TATimingCapturePrivate;

    FTATimingCaptureSourceState Result;
    Result.SourceType = TEXT("unreal_insights");
    Result.CaptureAttemptId = CaptureAttemptId;

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.Message =
            TEXT("invalid captureAttemptId: must match "
                 "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$");
        return Result;
    }

    FScopeLock Lock(&GOwnershipCS);
    EnsureInsightsDelegateBindingLocked();
    RefreshInsightsCompletionLocked();

    if (GInsightsOwnership.UsedAttemptIds.Contains(CaptureAttemptId))
    {
        Result.Message =
            TEXT("attempt_already_used: this attempt id already completed an "
                 "insights trace; reuse is refused.");
        return Result;
    }

    // Cross-attempt isolation (spec section 十) + external trace
    // protection (spec section 八): only the exact owner may stop.
    if (GInsightsOwnership.OwnerAttemptId != CaptureAttemptId)
    {
        Result.bGlobalActive = FTraceAuxiliary::IsConnected();
        // Same classification as Status (16.2.2.2a1 section 3):
        // pre-existing only when NO TAAgent attempt owns the source.
        Result.bPreexistingActive = Result.bGlobalActive
            && GInsightsOwnership.OwnerAttemptId.IsEmpty();
        Result.OwnerAttemptId = GInsightsOwnership.OwnerAttemptId;
        Result.ConnectionType =
            ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());
        Result.Message =
            TEXT("stop refused: this attempt is not the owner of the "
                 "insights trace source; existing trace untouched.");
        return Result;
    }

    if (!GInsightsOwnership.bStartIssued)
    {
        Result.Message =
            TEXT("stop refused: no insights trace was started by this "
                 "attempt.");
        return Result;
    }

    if (GInsightsOwnership.bStopIssued)
    {
        // Idempotent: never call FTraceAuxiliary::Stop() twice.
        return MakeInsightsStateSnapshot(
            CaptureAttemptId, true,
            TEXT("insights trace stop already issued."));
    }

    // Machine fact recorded BEFORE Stop(): after the trace disconnects,
    // GetTraceDestinationString() no longer reports the destination.
    const FString Requested = GInsightsOwnership.RequestedOutputPath;
    const FString ActualBeforeStop = GInsightsOwnership.ActualOutputPath;

    const bool bStopped = FTraceAuxiliary::Stop();
    GInsightsOwnership.bStopIssued = true;

    const bool bStillConnected = FTraceAuxiliary::IsConnected();

    if (!bStillConnected)
    {
        // The trace disconnected: the stop took effect. Record the
        // completion and release the attempt (spec section 十一).
        GInsightsLastCompletion = { CaptureAttemptId, ActualBeforeStop };
        GInsightsOwnership.UsedAttemptIds.Add(CaptureAttemptId);
        GInsightsOwnership.OwnerAttemptId.Empty();
        GInsightsOwnership.bStartIssued = false;
        GInsightsOwnership.bStopIssued = false;
        GInsightsOwnership.RequestedOutputPath.Empty();
        GInsightsOwnership.ActualOutputPath.Empty();

        Result.bSuccess = bStopped;
        Result.bStartIssued = true;
        Result.bStopIssued = true;
        Result.bGlobalActive = false;
        // Post-operation state (16.2.2.2a2 section 2): ownership is
        // released above, so the result reports OwnerAttemptId=""
        // (read from the released global) and bOwnedByThisAttempt=false
        // - NEVER the forbidden mix of post-operation OwnerAttemptId
        // with pre-operation bOwnedByThisAttempt. bStartIssued/
        // bStopIssued stay true as command facts describing this
        // operation's history.
        Result.OwnerAttemptId = GInsightsOwnership.OwnerAttemptId;
        Result.bOwnedByThisAttempt = false;
        Result.bOwnedActive = Result.bGlobalActive
            && Result.bOwnedByThisAttempt
            && Result.bStartIssued;
        Result.bWriteComplete = bStopped;
        Result.RequestedOutputPath = Requested;
        Result.ActualOutputPath = ActualBeforeStop;
        Result.TraceChannels = TEXT("cpu,frame,gpu,stats");
        Result.ConnectionType =
            ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());
        Result.Message = bStopped
            ? TEXT("insights trace stopped.")
            : TEXT("trace stop reported failure; the trace is no longer "
                   "connected (it may have stopped externally).");
        return Result;
    }

    // Stop was issued but the trace is still connected: never lie about
    // inactive (spec section 十七). The attempt keeps ownedActive=true
    // and the stop stays pending; a later Status refresh completes it
    // once the connection actually closes.
    Result.bSuccess = bStopped;
    Result.bStartIssued = true;
    Result.bStopIssued = true;
    Result.bGlobalActive = true;
    // Assignment order (16.2.2.2a1 patch): every ownedActive operand
    // must be assigned BEFORE the derivation. Deriving ownedActive
    // before bOwnedByThisAttempt is set would report false while the
    // trace is still connected - the exact "Stop=true, Status=false,
    // IsConnected=true" inconsistency the spec forbids.
    Result.bOwnedByThisAttempt = true;
    Result.bOwnedActive = Result.bGlobalActive
        && Result.bOwnedByThisAttempt
        && Result.bStartIssued;
    Result.bWritePending = false;
    Result.OwnerAttemptId = CaptureAttemptId;
    Result.RequestedOutputPath = Requested;
    Result.ActualOutputPath = ActualBeforeStop;
    Result.TraceChannels = TEXT("cpu,frame,gpu,stats");
    Result.ConnectionType =
        ConnectionTypeToString(FTraceAuxiliary::GetConnectionType());
    Result.Message = bStopped
        ? TEXT("trace stop issued but the trace is still connected; poll "
               "again for the disconnect.")
        : TEXT("trace stop reported failure and the trace is still "
               "connected.");
    return Result;
}


// ============================================================================
// Module shutdown cleanup (spec section 二十三).
// ============================================================================

void UTATimingCaptureToolset::ShutdownOwnedCaptures()
{
    using namespace TATimingCapturePrivate;

    FScopeLock Lock(&GOwnershipCS);

#if CSV_PROFILER
    // Best-effort EndCapture for a TAAgent-owned capture that is still
    // active. A still-queued BeginCapture cannot be cancelled (engine
    // limitation), and a capture that never went active is left alone —
    // but an external / pre-existing capture is NEVER touched here.
    if (!GCsvOwnership.OwnerAttemptId.IsEmpty()
        && GCsvOwnership.bStartIssued
        && !GCsvOwnership.bStopIssued)
    {
        if (FCsvProfiler::Get()->IsCapturing())
        {
            TSharedFuture<FString> Future = FCsvProfiler::Get()->EndCapture();
            if (Future.IsValid())
            {
                GCsvWriteFuture = Future;
                GCsvOwnership.bStopIssued = true;
            }
        }
    }
#endif

    // Same policy for the insights trace: only TAAgent-owned and only
    // when actually connected.
    if (!GInsightsOwnership.OwnerAttemptId.IsEmpty()
        && GInsightsOwnership.bStartIssued
        && !GInsightsOwnership.bStopIssued
        && FTraceAuxiliary::IsConnected())
    {
        FTraceAuxiliary::Stop();
        GInsightsOwnership.bStopIssued = true;
    }
}
