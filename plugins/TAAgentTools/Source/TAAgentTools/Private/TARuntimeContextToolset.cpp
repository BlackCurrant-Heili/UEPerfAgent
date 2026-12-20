#include "TARuntimeContextToolset.h"

#include "Editor.h"
#include "Editor/EditorEngine.h"
#include "LevelEditorViewport.h"

#include "Engine/World.h"
#include "EngineUtils.h"
#include "Engine/Engine.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"

#include "HAL/PlatformMisc.h"
#include "Misc/App.h"
#include "Misc/EngineVersion.h"
#include "Misc/Paths.h"
#include "UnrealClient.h"

namespace TARuntimeContextPrivate
{
    // 读取当前 Editor viewport 相机（只读）：
    // 优先取第一个透视 Level viewport client 的视图位置 / 旋转 / FOV。
    static FTARuntimeCameraState ReadViewportCameraState()
    {
        FTARuntimeCameraState Camera;

        if (!GEditor)
        {
            return Camera;
        }

        const TArray<FLevelEditorViewportClient*>& Clients =
            GEditor->GetLevelViewportClients();

        FLevelEditorViewportClient* Chosen = nullptr;
        for (FLevelEditorViewportClient* Client : Clients)
        {
            if (Client && Client->IsPerspective())
            {
                Chosen = Client;
                break;
            }
        }
        if (!Chosen && Clients.Num() > 0)
        {
            Chosen = Clients[0];
        }

        if (!Chosen)
        {
            return Camera;
        }

        const FVector Location = Chosen->GetViewLocation();
        const FRotator Rotation = Chosen->GetViewRotation();

        Camera.Transform = {
            static_cast<float>(Location.X),
            static_cast<float>(Location.Y),
            static_cast<float>(Location.Z),
            static_cast<float>(Rotation.Pitch),
            static_cast<float>(Rotation.Yaw),
            static_cast<float>(Rotation.Roll),
        };
        Camera.Fov = Chosen->ViewFOV;

        if (Chosen->Viewport)
        {
            const FIntPoint Size = Chosen->Viewport->GetSizeXY();
            if (Size.X > 0 && Size.Y > 0)
            {
                Camera.AspectRatio =
                    static_cast<float>(Size.X) / static_cast<float>(Size.Y);
            }
        }

        return Camera;
    }

    // 对请求路径做 exact 匹配（spec section 六）：
    // 1. 精确对象路径直接查找（不加载）；
    // 2. 与当前 Editor world 中的 camera actor 逐一做四种精确字符串
    //    身份比对（实例路径 / UClass 对象路径 / 类资产路径 / 类包名）。
    // 无名字搜索、无模糊匹配、无 viewport fallback。
    // 匹配 0 个或多个时返回 nullptr（多个 = 歧义，同样 fail closed）。
    static ACameraActor* FindExplicitCameraActor(
        UWorld* World, const FString& ObjectPath)
    {
        if (ACameraActor* Found =
                FindObject<ACameraActor>(nullptr, *ObjectPath))
        {
            return Found;
        }

        if (!World)
        {
            return nullptr;
        }

        ACameraActor* Match = nullptr;
        int32 MatchCount = 0;

        for (TActorIterator<ACameraActor> It(World); It; ++It)
        {
            ACameraActor* Actor = *It;

            if (!IsValid(Actor) || Actor->IsTemplate())
            {
                continue;
            }

            const UClass* ActorClass = Actor->GetClass();

            const bool bExactInstance =
                Actor->GetPathName() == ObjectPath;
            const bool bExactClassObject =
                ActorClass && ActorClass->GetPathName() == ObjectPath;
            const bool bExactClassAsset =
                ActorClass
                && ActorClass->GetClassPathName().ToString() == ObjectPath;
            const bool bExactClassPackage =
                ActorClass && ActorClass->GetOutermost()
                && ActorClass->GetOutermost()->GetName() == ObjectPath;

            if (bExactInstance || bExactClassObject
                || bExactClassAsset || bExactClassPackage)
            {
                Match = Actor;
                ++MatchCount;
            }
        }

        // 0 或 >1 都视为未命中（歧义绝不猜测，spec section 六）。
        return MatchCount == 1 ? Match : nullptr;
    }
}

FTARuntimeCaptureContext
UTARuntimeContextToolset::GetRuntimeCaptureContext(
    const FString& ExplicitCameraObjectPath)
{
    FTARuntimeCaptureContext Result;

    // --------------------------------------------------
    // Engine / Project identity（编辑器内始终可读）
    // --------------------------------------------------

    Result.EngineIdentity.EngineVersion =
        FEngineVersion::Current().ToString();
    Result.EngineIdentity.ProjectName =
        FApp::GetProjectName();
    Result.EngineIdentity.Platform =
        FPlatformMisc::GetUBTPlatform();

    Result.ProjectIdentity.ProjectPath =
        FPaths::GetProjectFilePath();

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    // --------------------------------------------------
    // Viewport identity（只读）
    // --------------------------------------------------

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    FIntPoint Size = FIntPoint::ZeroValue;
    if (FViewport* Viewport = GEditor->GetActiveViewport())
    {
        Size = Viewport->GetSizeXY();
    }

    Result.ViewportIdentity.Camera =
        TARuntimeContextPrivate::ReadViewportCameraState();

    if (Size.X <= 0 || Size.Y <= 0)
    {
        Result.Message = TEXT("editor viewport unavailable.");
        return Result;
    }

    Result.ViewportIdentity.Width = Size.X;
    Result.ViewportIdentity.Height = Size.Y;

    if (Result.ViewportIdentity.Camera.AspectRatio <= 0.f)
    {
        Result.ViewportIdentity.Camera.AspectRatio =
            static_cast<float>(Size.X) / static_cast<float>(Size.Y);
    }

    // --------------------------------------------------
    // Explicit camera identity（仅当请求了非空路径；spec section 六）
    // --------------------------------------------------

    if (!ExplicitCameraObjectPath.IsEmpty())
    {
        ACameraActor* Camera = TARuntimeContextPrivate::
            FindExplicitCameraActor(World, ExplicitCameraObjectPath);

        if (!Camera)
        {
            // 未命中（不存在或歧义）：fail closed，绝不回退到 viewport。
            Result.Message = FString::Printf(
                TEXT("explicit camera object not found: %s"),
                *ExplicitCameraObjectPath);
            return Result;
        }

        UCameraComponent* CameraComponent = Camera->GetCameraComponent();
        if (!CameraComponent)
        {
            Result.Message = FString::Printf(
                TEXT("explicit camera %s has no camera component"),
                *ExplicitCameraObjectPath);
            return Result;
        }

        const FVector Location = Camera->GetActorLocation();
        const FRotator Rotation = Camera->GetActorRotation();

        Result.ExplicitCameraIdentity.CameraObjectPath =
            ExplicitCameraObjectPath; // 请求路径原样回显（spec section 七）

        Result.ExplicitCameraIdentity.Transform = {
            static_cast<float>(Location.X),
            static_cast<float>(Location.Y),
            static_cast<float>(Location.Z),
            static_cast<float>(Rotation.Pitch),
            static_cast<float>(Rotation.Yaw),
            static_cast<float>(Rotation.Roll),
        };
        Result.ExplicitCameraIdentity.Fov = CameraComponent->FieldOfView;
        Result.ExplicitCameraIdentity.AspectRatio =
            CameraComponent->AspectRatio;
        if (Result.ExplicitCameraIdentity.AspectRatio <= 0.f)
        {
            Result.ExplicitCameraIdentity.AspectRatio =
                static_cast<float>(Size.X) / static_cast<float>(Size.Y);
        }
    }

    Result.bSuccess = true;
    Result.Message = TEXT("ok");
    return Result;
}
