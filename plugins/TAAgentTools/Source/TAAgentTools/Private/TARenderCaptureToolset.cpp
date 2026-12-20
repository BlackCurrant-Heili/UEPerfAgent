#include "TARenderCaptureToolset.h"

#include "IRenderDocPlugin.h"
#include "Misc/Paths.h"
#include "Misc/ScopeLock.h"
#include "HAL/FileManager.h"

#if PLATFORM_WINDOWS
#include "Windows/AllowWindowsPlatformTypes.h"
#include <Windows.h>
#include "Windows/HideWindowsPlatformTypes.h"
#endif

namespace
{
    /** Stage 16.3.1 ownership record: one attempt owns at most one
     *  RenderDoc raw identity per editor session. Static + critical
     *  section; the MCP bridge serializes tool calls on the game
     *  thread, the lock keeps the record consistent for any other
     *  entry point. */
    struct FTAOwnedRenderDocCapture
    {
        bool bActive = false;
        FString AttemptId;
        bool bComplete = false;
        FString RequestedOutputPath;
        FString ActualOutputPath;
    };

    /** 16.3.1a2 attempt-history closure: GTAOwnedRenderDocCapture
     *  above is ONLY the current pending owner. Attempt history is
     *  held separately - issued attempts are tombstoned in-process
     *  (permanent reuse fail-closure, independent of file existence)
     *  and completed attempts keep their canonical paths for honest
     *  historical status queries. */
    struct FTACompletedRenderDocCapture
    {
        FString AttemptId;
        FString RequestedOutputPath;
        FString ActualOutputPath;
    };

    FTAOwnedRenderDocCapture GTAOwnedRenderDocCapture;
    TSet<FString> GTAIssuedRenderDocAttemptIds;
    TMap<FString, FTACompletedRenderDocCapture>
        GTACompletedRenderDocCaptures;
    FCriticalSection GTARenderDocCaptureLock;

    static const TCHAR* CAPTURE_ROOT_RELATIVE =
        TEXT("Saved/TAAgent/Captures");
    static const TCHAR* RENDERDOC_DIRNAME = TEXT("renderdoc");

    bool IsValidCaptureAttemptId(const FString& AttemptId)
    {
        // Strict grammar ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ over the
        // FULL string (no trailing-newline quirk: every character is
        // checked explicitly, so control chars and non-ASCII are
        // rejected). Deliberately does not inherit the frozen 16.1
        // regex quirk.
        const int32 Len = AttemptId.Len();
        if (Len < 1 || Len > 128)
        {
            return false;
        }
        for (int32 Index = 0; Index < Len; ++Index)
        {
            const TCHAR Char = AttemptId[Index];
            const bool bAlnum = (Char >= TEXT('A') && Char <= TEXT('Z'))
                || (Char >= TEXT('a') && Char <= TEXT('z'))
                || (Char >= TEXT('0') && Char <= TEXT('9'));
            if (Index == 0)
            {
                if (!bAlnum)
                {
                    return false;
                }
            }
            else if (!bAlnum && Char != TEXT('.') && Char != TEXT('_')
                     && Char != TEXT('-'))
            {
                return false;
            }
        }
        return true;
    }

    FString GetCapturesRootPath()
    {
        // <ProjectRoot>/Saved/TAAgent/Captures (absolute, normalized).
        FString Root = FPaths::ConvertRelativePathToFull(
            FPaths::ProjectDir() / CAPTURE_ROOT_RELATIVE);
        FPaths::NormalizeFilename(Root);
        return Root;
    }

    FString GetCanonicalRenderDocOutputPath(
        const FString& CaptureAttemptId)
    {
        // <ProjectRoot>/Saved/TAAgent/Captures/<captureAttemptId>/
        //     renderdoc/renderdoc_<captureAttemptId>.rdc
        FString Path = FPaths::ConvertRelativePathToFull(
            GetCapturesRootPath() / CaptureAttemptId / RENDERDOC_DIRNAME
            / (TEXT("renderdoc_") + CaptureAttemptId + TEXT(".rdc")));
        FPaths::NormalizeFilename(Path);
        return Path;
    }

    bool IsLexicallyConfinedOutputPath(const FString& FullPath,
                                       const FString& CapturesRoot,
                                       const FString& CaptureAttemptId)
    {
        FString Relative = FullPath;
        FPaths::MakePathRelativeTo(Relative,
                                   *(CapturesRoot + TEXT("/")));
        FPaths::NormalizeFilename(Relative);
        FString Expected = CaptureAttemptId / RENDERDOC_DIRNAME
            / (TEXT("renderdoc_") + CaptureAttemptId + TEXT(".rdc"));
        FPaths::NormalizeFilename(Expected);
        return Relative == Expected;
    }

#if PLATFORM_WINDOWS
    bool TryGetPhysicalPath(const FString& InPath,
                            FString& OutPhysicalPath)
    {
        // Windows physical-path resolution (reparse points resolved).
        // ANY failure -> false: the caller fails closed before issuing
        // a capture (C++ mirror of the 16.2.3a2 realpath closure).
        const HANDLE Handle = CreateFileW(
            *InPath, 0, FILE_SHARE_READ | FILE_SHARE_WRITE
                | FILE_SHARE_DELETE,
            nullptr, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr);
        if (Handle == INVALID_HANDLE_VALUE)
        {
            return false;
        }
        const DWORD Length = GetFinalPathNameByHandleW(
            Handle, nullptr, 0, FILE_NAME_NORMALIZED);
        if (Length == 0)
        {
            CloseHandle(Handle);
            return false;
        }
        TArray<WCHAR> Buffer;
        Buffer.SetNum(Length);
        const DWORD Written = GetFinalPathNameByHandleW(
            Handle, Buffer.GetData(), Length, FILE_NAME_NORMALIZED);
        CloseHandle(Handle);
        if (Written == 0 || Written >= Length)
        {
            return false;
        }
        OutPhysicalPath = FString(Written, Buffer.GetData());
        if (OutPhysicalPath.StartsWith(TEXT("\\\\?\\")))
        {
            OutPhysicalPath.RightChopInline(4);
        }
        FPaths::NormalizeFilename(OutPhysicalPath);
        return true;
    }

    bool PathEqualsWindows(const FString& A, const FString& B)
    {
        return A.Equals(B, ESearchCase::IgnoreCase);
    }

    FString MakeRelativeWindows(const FString& Path, const FString& Root)
    {
        FString Relative = Path;
        FPaths::MakePathRelativeTo(Relative, *(Root + TEXT("/")));
        FPaths::NormalizeFilename(Relative);
        return Relative;
    }
#else
    bool TryGetPhysicalPath(const FString& InPath,
                            FString& OutPhysicalPath)
    {
        // Non-Windows: no physical resolution available -> fail closed.
        return false;
    }

    bool PathEqualsWindows(const FString& A, const FString& B)
    {
        return A == B;
    }

    FString MakeRelativeWindows(const FString& Path, const FString& Root)
    {
        FString Relative = Path;
        FPaths::MakePathRelativeTo(Relative, *(Root + TEXT("/")));
        FPaths::NormalizeFilename(Relative);
        return Relative;
    }
#endif

    bool IsPhysicalLineageOk(const FString& PhysicalRenderDocDir,
                             const FString& PhysicalCapturesRoot,
                             const FString& CaptureAttemptId)
    {
        // relpath(physical renderdoc dir, physical Captures root) must
        // be exactly "<captureAttemptId>/renderdoc" - a junction or
        // symlink pointing anywhere else (outside the project, at a
        // sibling attempt, at the root itself) fails closed.
        const FString Relative = MakeRelativeWindows(
            PhysicalRenderDocDir, PhysicalCapturesRoot);
        if (Relative.StartsWith(TEXT("..")))
        {
            return false;
        }
        FString Expected = CaptureAttemptId / RENDERDOC_DIRNAME;
        FPaths::NormalizeFilename(Expected);
        return PathEqualsWindows(Relative, Expected);
    }
}


FTARenderCaptureResult
UTARenderCaptureToolset::CaptureRenderDocFrame(
    const FString& CaptureAttemptId
)
{
    FTARenderCaptureResult Result;
    Result.CaptureAttemptId = CaptureAttemptId;

    if (!IsInGameThread())
    {
        Result.Message = TEXT(
            "CaptureRenderDocFrame must be called on the game thread "
            "(the engine RenderDoc plugin requires it). No capture was "
            "issued.");
        return Result;
    }

    if (!IsValidCaptureAttemptId(CaptureAttemptId))
    {
        Result.Message = TEXT(
            "captureAttemptId rejected by the strict attempt grammar "
            "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ (full string, ASCII "
            "only). No capture was issued.");
        return Result;
    }

    if (!IRenderDocPlugin::IsAvailable())
    {
        Result.Message = TEXT(
            "RenderDoc Plugin is not available. Enable RenderDoc and "
            "attach it at editor startup. No capture was issued.");
        return Result;
    }

    const FString CapturesRoot = GetCapturesRootPath();
    const FString OutputPath =
        GetCanonicalRenderDocOutputPath(CaptureAttemptId);

    if (!IsLexicallyConfinedOutputPath(OutputPath, CapturesRoot,
                                       CaptureAttemptId))
    {
        Result.Message = TEXT(
            "canonical output path failed lexical confinement under "
            "<ProjectRoot>/Saved/TAAgent/Captures. No capture was "
            "issued.");
        return Result;
    }

    // Ownership gate: the issued-attempt tombstone comes FIRST
    // (16.3.1a2 - one captureAttemptId -> at most one RenderDoc raw
    // identity, permanent and independent of file existence), then the
    // cross-attempt refusal. Refusals keep the existing records
    // untouched.
    {
        FScopeLock Lock(&GTARenderDocCaptureLock);
        if (GTAIssuedRenderDocAttemptIds.Contains(CaptureAttemptId))
        {
            // 16.3.1a1 closure: a refused issue never claims ownership
            // and carries no capture-state flags - bOwnedByThisAttempt
            // stays false (owned=true + issued=false is never legal).
            // On attempt reuse the requester itself remains visible
            // via OwnerAttemptId and its canonical paths are echoed
            // from the pending record or the completed history.
            Result.OwnerAttemptId = CaptureAttemptId;
            const bool bStillPending =
                (GTAOwnedRenderDocCapture.bActive
                 && GTAOwnedRenderDocCapture.AttemptId
                     == CaptureAttemptId);
            const FTACompletedRenderDocCapture* Completed =
                GTACompletedRenderDocCaptures.Find(CaptureAttemptId);
            if (bStillPending)
            {
                Result.RequestedOutputPath =
                    GTAOwnedRenderDocCapture.RequestedOutputPath;
                Result.ActualOutputPath =
                    GTAOwnedRenderDocCapture.ActualOutputPath;
                Result.Message = TEXT(
                    "capture attempt already owns a pending "
                    "capture; attempt reuse is fail-closed. No new "
                    "capture was issued.");
            }
            else if (Completed != nullptr)
            {
                Result.RequestedOutputPath =
                    Completed->RequestedOutputPath;
                Result.ActualOutputPath =
                    Completed->ActualOutputPath;
                Result.Message = TEXT(
                    "capture attempt already completed; one attempt "
                    "owns at most one RenderDoc raw identity. "
                    "Attempt reuse is fail-closed; no new capture "
                    "was issued.");
            }
            else
            {
                // Defensive fallback: tombstoned but neither pending
                // nor in the completed history (not reachable via the
                // public lifecycle; fail closed regardless).
                Result.RequestedOutputPath = OutputPath;
                Result.ActualOutputPath = OutputPath;
                Result.Message = TEXT(
                    "capture attempt already issued a RenderDoc raw "
                    "identity; attempt reuse is fail-closed. No new "
                    "capture was issued.");
            }
            return Result;
        }
        if (GTAOwnedRenderDocCapture.bActive)
        {
            // Another attempt owns a pending capture; this attempt is
            // refused and the owner is retained. A refused issue never
            // claims ownership and carries no capture-state flags.
            Result.OwnerAttemptId = GTAOwnedRenderDocCapture.AttemptId;
            Result.RequestedOutputPath =
                GTAOwnedRenderDocCapture.RequestedOutputPath;
            Result.ActualOutputPath =
                GTAOwnedRenderDocCapture.ActualOutputPath;
            Result.Message = TEXT(
                "another capture attempt owns the RenderDoc "
                "primitive; this attempt is refused and the owner "
                "is retained. No capture was issued.");
            return Result;
        }
    }

    // Existing-output gate: a file already at the canonical path is
    // never overwritten or deleted (the engine plugin itself deletes
    // before moving, so we must refuse first).
    if (IFileManager::Get().FileExists(*OutputPath))
    {
        Result.Message = TEXT(
            "an existing capture file is present at the canonical "
            "output path; fail closed. It is never overwritten, "
            "deleted or claimed. No capture was issued.");
        return Result;
    }

    const FString RenderDocDir = FPaths::GetPath(OutputPath);
    if (!IFileManager::Get().MakeDirectory(*RenderDocDir, true))
    {
        Result.Message = TEXT(
            "failed to create the canonical renderdoc output "
            "directory. No capture was issued.");
        return Result;
    }

    // Real-path lineage: resolve the PHYSICAL path of the renderdoc
    // directory and of the Captures root; any resolution failure or
    // lineage mismatch fails closed BEFORE the capture.
    {
        FString PhysicalRenderDocDir;
        FString PhysicalCapturesRoot;
        if (!IFileManager::Get().MakeDirectory(*CapturesRoot, true)
            || !TryGetPhysicalPath(RenderDocDir, PhysicalRenderDocDir)
            || !TryGetPhysicalPath(CapturesRoot,
                                   PhysicalCapturesRoot)
            || !IsPhysicalLineageOk(PhysicalRenderDocDir,
                                    PhysicalCapturesRoot,
                                    CaptureAttemptId))
        {
            Result.Message = TEXT(
                "physical path resolution failed or the renderdoc "
                "output directory does not physically live at "
                "<Captures>/<captureAttemptId>/renderdoc "
                "(junction/symlink escape). No capture was issued.");
            return Result;
        }
    }

    {
        FScopeLock Lock(&GTARenderDocCaptureLock);
        GTAOwnedRenderDocCapture.bActive = true;
        GTAOwnedRenderDocCapture.AttemptId = CaptureAttemptId;
        GTAOwnedRenderDocCapture.bComplete = false;
        GTAOwnedRenderDocCapture.RequestedOutputPath = OutputPath;
        GTAOwnedRenderDocCapture.ActualOutputPath = OutputPath;
        // 16.3.1a2 closure: the issued-attempt tombstone is recorded
        // atomically with the ownership record, BEFORE the engine call
        // is issued - the issued=>owned=>pending state and the
        // permanent reuse fail-closure can never diverge.
        GTAIssuedRenderDocAttemptIds.Add(CaptureAttemptId);
    }

    // Direct engine plugin API only (no console command, no keystroke
    // automation, no UI click, no subprocess). The API is void and
    // asynchronous: issuing it is NOT capture completion, and the
    // plugin's internal queue state is not publicly queryable.
    IRenderDocPlugin::Get().CaptureFrame(nullptr, 0, OutputPath);

    Result.bSuccess = true;
    Result.bCaptureIssued = true;
    Result.bCapturePending = true;
    Result.bCaptureComplete = false;
    Result.bOwnedByThisAttempt = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    Result.RequestedOutputPath = OutputPath;
    Result.ActualOutputPath = OutputPath;
    Result.Message = TEXT(
        "capture issued to the engine RenderDoc plugin. Command issued "
        "is not capture complete: poll GetRenderDocCaptureStatus until "
        "the exact owned output path exists on disk. Engine caveats: "
        "if the plugin has another capture in progress or a deferred "
        "CVar (renderdoc.CaptureDelay / CaptureFrameCount / "
        "CaptureAllActivity) is active, the capture may not land at "
        "the owned path and the status stays pending.");

    return Result;
}


FTARenderCaptureStatus
UTARenderCaptureToolset::GetRenderDocCaptureStatus(
    const FString& CaptureAttemptId
)
{
    FTARenderCaptureStatus Result;
    Result.CaptureAttemptId = CaptureAttemptId;

    if (!IsInGameThread())
    {
        Result.Message = TEXT(
            "GetRenderDocCaptureStatus must be called on the game "
            "thread.");
        return Result;
    }

    if (!IsValidCaptureAttemptId(CaptureAttemptId))
    {
        Result.Message = TEXT(
            "captureAttemptId rejected by the strict attempt grammar "
            "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ (full string, ASCII "
            "only).");
        return Result;
    }

    const FString OutputPath =
        GetCanonicalRenderDocOutputPath(CaptureAttemptId);

    // Pure query: stat exactly the canonical path. No directory
    // search, no ownership inference from other files, no side
    // effects of any kind.
    const int64 Size = IFileManager::Get().FileSize(*OutputPath);
    Result.bExists = (Size >= 0);
    Result.FileSizeBytes = Result.bExists ? Size : 0;

    FScopeLock Lock(&GTARenderDocCaptureLock);
    if (GTAOwnedRenderDocCapture.bActive
        && GTAOwnedRenderDocCapture.AttemptId == CaptureAttemptId)
    {
        // 16.3.1a1 closure: complete <=> the exact owned output path
        // exists - DERIVED from disk truth at query time (no latch; a
        // latched complete would break complete<=>exists if the file
        // ever vanished). File-ready stability/hashing is 16.3.2;
        // frame identity is 16.4 - neither is claimed here.
        GTAOwnedRenderDocCapture.bComplete = Result.bExists;
        if (Result.bExists)
        {
            // 16.3.1a2 handoff: the FIRST observation of the exact
            // owned output path completes the attempt - the record is
            // written to the completed history and the current
            // pending-owner slot is RELEASED (bActive = false) so a
            // completed attempt never blocks a different future
            // attempt. Releasing the blocking slot is NOT forgetting
            // the attempt: the issued-attempt tombstone + completed
            // history keep it queryable.
            FTACompletedRenderDocCapture Completed;
            Completed.AttemptId = CaptureAttemptId;
            Completed.RequestedOutputPath =
                GTAOwnedRenderDocCapture.RequestedOutputPath;
            Completed.ActualOutputPath =
                GTAOwnedRenderDocCapture.ActualOutputPath;
            GTACompletedRenderDocCaptures.Add(CaptureAttemptId,
                                              Completed);
            GTAOwnedRenderDocCapture.bActive = false;
        }
        Result.bCaptureIssued = true;
        Result.bCapturePending = !Result.bExists;
        Result.bCaptureComplete = Result.bExists;
        Result.bOwnedByThisAttempt = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.RequestedOutputPath =
            GTAOwnedRenderDocCapture.RequestedOutputPath;
        Result.ActualOutputPath =
            GTAOwnedRenderDocCapture.ActualOutputPath;
        Result.bSuccess = true;
        Result.Message = Result.bCaptureComplete
            ? TEXT(
                "capture complete: the exact owned output path exists "
                "on disk (completion is path existence only; stability/"
                "hash proof is 16.3.2, frame identity is 16.4).")
            : TEXT(
                "capture pending: issued but the exact owned output "
                "path does not exist yet. Poll again.");
    }
    else if (GTAIssuedRenderDocAttemptIds.Contains(CaptureAttemptId))
    {
        // 16.3.1a2 historical status: this attempt WAS issued and its
        // pending-owner slot was released (release happens only at
        // completion), so it is never degraded to preexisting/unknown
        // ownership. The 16.3.1a1 derived discipline is kept:
        // complete == bExists at query time (a completed attempt whose
        // file was externally removed reports pending again - the raw
        // identity was still issued exactly once).
        const FTACompletedRenderDocCapture* Completed =
            GTACompletedRenderDocCaptures.Find(CaptureAttemptId);
        Result.bCaptureIssued = true;
        Result.bCapturePending = !Result.bExists;
        Result.bCaptureComplete = Result.bExists;
        Result.bOwnedByThisAttempt = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.RequestedOutputPath = (Completed != nullptr)
            ? Completed->RequestedOutputPath : OutputPath;
        Result.ActualOutputPath = (Completed != nullptr)
            ? Completed->ActualOutputPath : OutputPath;
        Result.bSuccess = true;
        Result.Message = Result.bCaptureComplete
            ? TEXT(
                "capture attempt completed: the exact owned output "
                "path exists on disk. The pending ownership slot was "
                "released at completion; this attempt no longer "
                "blocks other attempts.")
            : TEXT(
                "capture attempt recorded as issued but the exact "
                "owned output path does not exist on disk (externally "
                "removed or never landed). The attempt no longer "
                "blocks other attempts.");
    }
    else if (GTAOwnedRenderDocCapture.bActive)
    {
        // Another attempt owns the primitive; report that record
        // faithfully and do not touch it. This query is read-only.
        // 16.3.1a1 closure: never project the owner's capture-state
        // flags onto the requester - the requester's flags stay all
        // false; the owner's canonical paths are honestly echoed.
        Result.bOwnedByThisAttempt = false;
        Result.OwnerAttemptId = GTAOwnedRenderDocCapture.AttemptId;
        Result.RequestedOutputPath =
            GTAOwnedRenderDocCapture.RequestedOutputPath;
        Result.ActualOutputPath =
            GTAOwnedRenderDocCapture.ActualOutputPath;
        Result.bSuccess = true;
        Result.Message = TEXT(
            "another capture attempt owns the RenderDoc primitive "
            "(owner retained). This status query is read-only.");
    }
    else
    {
        Result.bSuccess = true;
        Result.Message = Result.bExists
            ? TEXT(
                "preexisting capture file at the canonical output "
                "path; not owned by this pipeline and never "
                "overwritten, deleted or claimed.")
            : TEXT(
                "no capture and no ownership record for this attempt.");
    }

    return Result;
}
