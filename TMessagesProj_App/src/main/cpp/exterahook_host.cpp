#include <jni.h>
#include <exterahook.h>

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *) {
    return ExteraHookJniOnLoad(vm);
}

JNIEXPORT void JNICALL JNI_OnUnload(JavaVM *vm, void *) {
    ExteraHookJniOnUnload(vm);
}
