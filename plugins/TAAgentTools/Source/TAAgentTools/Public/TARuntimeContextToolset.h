#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TARuntimeContextToolset.generated.h"


// 引擎身份（16.2.1 runtime context 契约，spec section 三）。
USTRUCT(BlueprintType)
struct FTARuntimeEngineIdentity
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FString EngineVersion;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FString ProjectName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FString Platform;
};


// 项目身份。
USTRUCT(BlueprintType)
struct FTARuntimeProjectIdentity
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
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

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    TArray<float> Transform;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    float Fov = 0.f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    float AspectRatio = 0.f;
};


// 当前 Editor viewport 身份。
USTRUCT(BlueprintType)
struct FTARuntimeViewportIdentity
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    int32 Width = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    int32 Height = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FTARuntimeCameraState Camera;
};


// Explicit camera 身份（仅在请求了 cameraObjectPath 时填充）。
USTRUCT(BlueprintType)
struct FTARuntimeExplicitCameraIdentity
{
    GENERATED_BODY()

    // 请求路径的原样回显（绝不替换成其它相机，spec section 七）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FString CameraObjectPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    TArray<float> Transform;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    float Fov = 0.f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    float AspectRatio = 0.f;
};


USTRUCT(BlueprintType)
struct FTARuntimeCaptureContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FTARuntimeEngineIdentity EngineIdentity;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FTARuntimeProjectIdentity ProjectIdentity;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
    FTARuntimeViewportIdentity ViewportIdentity;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Runtime")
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
