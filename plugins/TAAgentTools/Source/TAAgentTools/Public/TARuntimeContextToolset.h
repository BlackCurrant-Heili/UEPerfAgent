#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TARuntimeContextToolset.generated.h"


// 引擎身份（16.2.1 runtime context 契约，spec section 三）。
USTRUCT(BlueprintType)
struct FTARuntimeEngineIdentity
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString EngineVersion;

    UPROPERTY(BlueprintReadOnly)
    FString ProjectName;

    UPROPERTY(BlueprintReadOnly)
    FString Platform;
};


// 项目身份。
USTRUCT(BlueprintType)
struct FTARuntimeProjectIdentity
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ProjectPath;
};


// 相机状态（viewport 相机 / explicit 相机共用）。
// Transform = [locationX, locationY, locationZ,
//              rotationPitch, rotationYaw, rotationRoll]
// UE world 坐标（cm）、UE Rotator（度）。
USTRUCT(BlueprintType)
struct FTARuntimeCameraState
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    TArray<float> Transform;

    UPROPERTY(BlueprintReadOnly)
    float Fov = 0.f;

    UPROPERTY(BlueprintReadOnly)
    float AspectRatio = 0.f;
};


// 当前 Editor viewport 身份。
USTRUCT(BlueprintType)
struct FTARuntimeViewportIdentity
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 Width = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 Height = 0;

    UPROPERTY(BlueprintReadOnly)
    FTARuntimeCameraState Camera;
};


// Explicit camera 身份（仅在请求了 cameraObjectPath 时填充）。
USTRUCT(BlueprintType)
struct FTARuntimeExplicitCameraIdentity
{
    GENERATED_BODY()

    // 请求路径的原样回显（绝不替换成其它相机，spec section 七）。
    UPROPERTY(BlueprintReadOnly)
    FString CameraObjectPath;

    UPROPERTY(BlueprintReadOnly)
    TArray<float> Transform;

    UPROPERTY(BlueprintReadOnly)
    float Fov = 0.f;

    UPROPERTY(BlueprintReadOnly)
    float AspectRatio = 0.f;
};


USTRUCT(BlueprintType)
struct FTARuntimeCaptureContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly)
    FTARuntimeEngineIdentity EngineIdentity;

    UPROPERTY(BlueprintReadOnly)
    FTARuntimeProjectIdentity ProjectIdentity;

    UPROPERTY(BlueprintReadOnly)
    FTARuntimeViewportIdentity ViewportIdentity;

    UPROPERTY(BlueprintReadOnly)
    FTARuntimeExplicitCameraIdentity ExplicitCameraIdentity;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTARuntimeContextToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    // 16.2.1 capture pipeline 的只读 runtime context（spec section 三）：
    // 无 Scene mutation、无 Camera movement、无 PIE、无 console command、
    // 无 capture。
    //
    // LOCKED argument schema（16.2.1.1，spec section 四）：
    //     {"explicitCameraObjectPath": null | exact path string}
    // null / 缺省 / "" -> 当前 Editor viewport 相机。
    // 非空 path        -> 仅对该精确路径做 exact object/class identity
    //                    匹配（无名字搜索、无模糊匹配、无 viewport
    //                    fallback）；返回的 explicitCameraIdentity 原样
    //                    回显请求路径。
    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Runtime",
        meta=(AICallable)
    )
    static FTARuntimeCaptureContext GetRuntimeCaptureContext(
        const FString& ExplicitCameraObjectPath = TEXT(""));
};
