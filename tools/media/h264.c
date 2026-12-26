/* 64-bit Media Foundation H.264 status adapter for the Wine 11 GStreamer
 * transform. The builtin class factory and this adapter both instantiate
 * the same encoder. No other encoder or media type is registered here. */
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mftransform.h>
#include <mferror.h>
#include "stream.h"
#include <wmcodecdsp.h>

DEFINE_GUID(CLSID_WinHarborH264, 0x137a320d, 0x5a2f, 0x4903,
            0xb9, 0x54, 0xd8, 0x69, 0x88, 0x5e, 0x7f, 0x49);
DEFINE_GUID(CLSID_WineH264Encoder, 0x6c34de69, 0x4670, 0x46cd,
            0x8c, 0xb4, 0x1f, 0x2f, 0xa1, 0xdf, 0xfb, 0x65);

struct encoder {
    IMFTransform transform;
    ICodecAPI codec;
    IMFTransform *inner;
    ICodecAPI *settings;
    LONG refs;
    CRITICAL_SECTION lock;
    BOOL blocked, draining, probe, have_start, have_offset;
    LONGLONG start, offset;
    MFT_OUTPUT_DATA_BUFFER pending;
    DWORD status;
    BYTE header[4096];
    UINT32 length;
};

static void discard(struct encoder *e);

static struct encoder *encoder(IMFTransform *p)
{
    return CONTAINING_RECORD(p, struct encoder, transform);
}

static struct encoder *owner(ICodecAPI *p)
{
    return CONTAINING_RECORD(p, struct encoder, codec);
}

static ULONG WINAPI add_ref(IMFTransform *p)
{
    return InterlockedIncrement(&encoder(p)->refs);
}

static ULONG WINAPI release(IMFTransform *p)
{
    struct encoder *e = encoder(p);
    ULONG refs = InterlockedDecrement(&e->refs);
    if (!refs) {
        discard(e);
        if (e->settings) ICodecAPI_Release(e->settings);
        IMFTransform_Release(e->inner);
        DeleteCriticalSection(&e->lock);
        free(e);
    }
    return refs;
}

static HRESULT WINAPI query(IMFTransform *p, REFIID id, void **result)
{
    if (!result) return E_POINTER;
    *result = NULL;
    if (IsEqualIID(id, &IID_IUnknown) || IsEqualIID(id, &IID_IMFTransform))
        *result = p;
    else if (IsEqualIID(id, &IID_ICodecAPI) && encoder(p)->settings)
        *result = &encoder(p)->codec;
    else
        return E_NOINTERFACE;
    add_ref(p);
    return S_OK;
}

/* The settings interface must return the same IUnknown as the transform.
 * Forward every settings query, including unsupported codec parameters. */
static HRESULT WINAPI codec_query(ICodecAPI *p, REFIID id, void **result)
{
    return query(&owner(p)->transform, id, result);
}

static ULONG WINAPI codec_add_ref(ICodecAPI *p)
{
    return add_ref(&owner(p)->transform);
}

static ULONG WINAPI codec_release(ICodecAPI *p)
{
    return release(&owner(p)->transform);
}

#define SETTINGS(method, params, ...)                                       \
    static HRESULT WINAPI method params                                     \
    {                                                                       \
        ICodecAPI *api = owner(p)->settings;                                \
        return api->lpVtbl->method(api, __VA_ARGS__);                       \
    }

SETTINGS(IsSupported, (ICodecAPI *p, const GUID *key), key)
SETTINGS(IsModifiable, (ICodecAPI *p, const GUID *key), key)
SETTINGS(GetParameterRange, (ICodecAPI *p, const GUID *key, VARIANT *lo, VARIANT *hi, VARIANT *step),
         key, lo, hi, step)
SETTINGS(GetParameterValues, (ICodecAPI *p, const GUID *key, VARIANT **values, ULONG *n), key, values, n)
SETTINGS(GetDefaultValue, (ICodecAPI *p, const GUID *key, VARIANT *value), key, value)
SETTINGS(GetValue, (ICodecAPI *p, const GUID *key, VARIANT *value), key, value)
SETTINGS(SetValue, (ICodecAPI *p, const GUID *key, VARIANT *value), key, value)
SETTINGS(RegisterForEvent, (ICodecAPI *p, const GUID *key, LONG_PTR user), key, user)
SETTINGS(UnregisterForEvent, (ICodecAPI *p, const GUID *key), key)
SETTINGS(SetValueWithNotify, (ICodecAPI *p, const GUID *key, VARIANT *value, GUID **keys, ULONG *n),
         key, value, keys, n)
SETTINGS(SetAllDefaultsWithNotify, (ICodecAPI *p, GUID **keys, ULONG *n), keys, n)
SETTINGS(GetAllSettings, (ICodecAPI *p, IStream *s), s)
SETTINGS(SetAllSettings, (ICodecAPI *p, IStream *s), s)
SETTINGS(SetAllSettingsWithNotify, (ICodecAPI *p, IStream *s, GUID **keys, ULONG *n), s, keys, n)

static HRESULT WINAPI SetAllDefaults(ICodecAPI *p)
{
    return ICodecAPI_SetAllDefaults(owner(p)->settings);
}

static ICodecAPIVtbl settings_vtbl = {
    codec_query, codec_add_ref, codec_release, IsSupported, IsModifiable,
    GetParameterRange, GetParameterValues, GetDefaultValue, GetValue, SetValue,
    RegisterForEvent, UnregisterForEvent, SetAllDefaults, SetValueWithNotify,
    SetAllDefaultsWithNotify, GetAllSettings, SetAllSettings, SetAllSettingsWithNotify
};

#define FORWARD(method, params, ...)                                        \
    static HRESULT WINAPI method params                                     \
    {                                                                       \
        IMFTransform *m = encoder(p)->inner;                                \
        return m->lpVtbl->method(m, __VA_ARGS__);                           \
    }

FORWARD(GetStreamLimits, (IMFTransform *p, DWORD *a, DWORD *b, DWORD *c, DWORD *d), a, b, c, d)
FORWARD(GetStreamCount, (IMFTransform *p, DWORD *inputs, DWORD *outputs), inputs, outputs)
FORWARD(GetStreamIDs, (IMFTransform *p, DWORD a, DWORD *b, DWORD c, DWORD *d), a, b, c, d)
FORWARD(GetInputStreamInfo, (IMFTransform *p, DWORD id, MFT_INPUT_STREAM_INFO *info), id, info)
FORWARD(GetOutputStreamInfo, (IMFTransform *p, DWORD id, MFT_OUTPUT_STREAM_INFO *info), id, info)
FORWARD(GetAttributes, (IMFTransform *p, IMFAttributes **attrs), attrs)
FORWARD(GetInputStreamAttributes, (IMFTransform *p, DWORD id, IMFAttributes **attrs), id, attrs)
FORWARD(GetOutputStreamAttributes, (IMFTransform *p, DWORD id, IMFAttributes **attrs), id, attrs)
FORWARD(DeleteInputStream, (IMFTransform *p, DWORD id), id)
FORWARD(AddInputStreams, (IMFTransform *p, DWORD count, DWORD *ids), count, ids)
FORWARD(GetInputAvailableType, (IMFTransform *p, DWORD id, DWORD i, IMFMediaType **type), id, i, type)
FORWARD(GetOutputAvailableType, (IMFTransform *p, DWORD id, DWORD i, IMFMediaType **type), id, i, type)
FORWARD(GetInputCurrentType, (IMFTransform *p, DWORD id, IMFMediaType **type), id, type)
/* The Wine encoder exposes parameter sets only inside its first Annex B
 * access unit. Generate one using a private transform to avoid consuming the
 * application's first frame, starting its clock, or mutating its pipeline. */
static DWORD start_code(const BYTE *data, DWORD size, DWORD offset)
{
    for (DWORD i = offset; i + 3 < size; ++i)
        if (!data[i] && !data[i + 1] && data[i + 2] == 1) return i;
    return size;
}

static UINT32 parameter_sets(const BYTE *data, DWORD size, BYTE *header, UINT32 capacity)
{
    UINT32 length = 0;
    unsigned want = 7;
    DWORD offset = start_code(data, size, 0);
    while (offset < size && want <= 8) {
        DWORD begin = offset + 3;
        offset = start_code(data, size, begin);
        if ((data[begin] & 31) != want) continue;
        DWORD end = offset;
        while (end > begin && !data[end - 1]) --end;
        if (end - begin < 2 || capacity - length < 4 || end - begin > capacity - length - 4)
            return 0;
        memcpy(header + length, "\0\0\0\1", 4);
        length += 4;
        memcpy(header + length, data + begin, end - begin);
        length += end - begin;
        ++want;
    }
    return want == 9 ? length : 0;
}

static HRESULT make_sample(DWORD size, IMFSample **sample)
{
    IMFMediaBuffer *buffer;
    HRESULT hr = MFCreateMemoryBuffer(size, &buffer);
    if (FAILED(hr)) return hr;
    hr = MFCreateSample(sample);
    if (SUCCEEDED(hr)) hr = IMFSample_AddBuffer(*sample, buffer);
    IMFMediaBuffer_Release(buffer);
    return hr;
}

static HRESULT blank_frame(IMFMediaType *type, IMFSample **sample)
{
    UINT64 size, fps;
    GUID format;
    if (FAILED(IMFMediaType_GetUINT64(type, &MF_MT_FRAME_SIZE, &size)) ||
        FAILED(IMFMediaType_GetUINT64(type, &MF_MT_FRAME_RATE, &fps)) ||
        FAILED(IMFMediaType_GetGUID(type, &MF_MT_SUBTYPE, &format)))
        return MF_E_INVALIDMEDIATYPE;
    UINT32 w = size >> 32, h = (UINT32)size;
    if (!w || !h || w > 8192 || h > 8192 || (w | h) & 1 || !(fps >> 32) || !(UINT32)fps)
        return MF_E_INVALIDMEDIATYPE;
    DWORD bytes = IsEqualGUID(&format, &MFVideoFormat_YUY2) ? w * h * 2 : w * h * 3 / 2;
    HRESULT hr = make_sample(bytes, sample);
    if (FAILED(hr)) return hr;
    IMFMediaBuffer *buffer;
    hr = IMFSample_GetBufferByIndex(*sample, 0, &buffer);
    if (FAILED(hr)) return hr;
    BYTE *data;
    if (SUCCEEDED(hr = IMFMediaBuffer_Lock(buffer, &data, NULL, NULL))) {
        memset(data, 128, bytes);
        IMFMediaBuffer_Unlock(buffer);
        hr = IMFMediaBuffer_SetCurrentLength(buffer, bytes);
    }
    IMFMediaBuffer_Release(buffer);
    if (SUCCEEDED(hr)) hr = IMFSample_SetSampleTime(*sample, 0);
    if (SUCCEEDED(hr)) hr = IMFSample_SetSampleDuration(*sample, 10000000LL * (UINT32)fps / (fps >> 32));
    return hr;
}

static void make_header(struct encoder *e, IMFMediaType *out)
{
    IMFTransform *m = NULL;
    IMFMediaType *in = NULL;
    IMFSample *frame = NULL;
    MFT_OUTPUT_STREAM_INFO info;
    MFT_OUTPUT_DATA_BUFFER output = {0};
    DWORD status;
    if (FAILED(CoCreateInstance(&CLSID_WineH264Encoder, NULL, CLSCTX_INPROC_SERVER,
                                &IID_IMFTransform, (void **)&m))) return;
    if (FAILED(IMFTransform_SetOutputType(m, 0, out, 0))) goto done;
    if (FAILED(IMFTransform_GetInputCurrentType(e->inner, 0, &in))) {
        for (DWORD i = 0; i < 8; ++i) {
            GUID format;
            if (FAILED(IMFTransform_GetInputAvailableType(m, 0, i, &in))) goto done;
            if (SUCCEEDED(IMFMediaType_GetGUID(in, &MF_MT_SUBTYPE, &format)) &&
                IsEqualGUID(&format, &MFVideoFormat_NV12)) break;
            IMFMediaType_Release(in);
            in = NULL;
        }
        if (!in) goto done;
    }
    if (FAILED(IMFTransform_SetInputType(m, 0, in, 0)) ||
        FAILED(IMFTransform_GetOutputStreamInfo(m, 0, &info)) ||
        !info.cbSize || info.cbSize > 16777216 ||
        FAILED(blank_frame(in, &frame)) || FAILED(make_sample(info.cbSize, &output.pSample)) ||
        FAILED(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0)) ||
        FAILED(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0)) ||
        FAILED(IMFTransform_ProcessInput(m, 0, frame, 0)) ||
        FAILED(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_END_OF_STREAM, 0)) ||
        FAILED(IMFTransform_ProcessMessage(m, MFT_MESSAGE_COMMAND_DRAIN, 0)) ||
        FAILED(IMFTransform_ProcessOutput(m, 0, 1, &output, &status))) goto done;
    IMFMediaBuffer *buffer;
    if (SUCCEEDED(IMFSample_ConvertToContiguousBuffer(output.pSample, &buffer))) {
        BYTE *data;
        DWORD length;
        if (SUCCEEDED(IMFMediaBuffer_Lock(buffer, &data, NULL, &length))) {
            e->length = parameter_sets(data, length, e->header, sizeof(e->header));
            IMFMediaBuffer_Unlock(buffer);
        }
        IMFMediaBuffer_Release(buffer);
    }
done:
    if (output.pEvents) IMFCollection_Release(output.pEvents);
    if (output.pSample) IMFSample_Release(output.pSample);
    if (frame) IMFSample_Release(frame);
    if (in) IMFMediaType_Release(in);
    IMFTransform_Release(m);
}

static HRESULT WINAPI GetOutputCurrentType(IMFTransform *p, DWORD id, IMFMediaType **type)
{
    if (!type) return E_POINTER;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    HRESULT hr = IMFTransform_GetOutputCurrentType(e->inner, id, type);
    UINT32 length;
    if (FAILED(hr) || SUCCEEDED(IMFMediaType_GetBlobSize(*type, &MF_MT_MPEG_SEQUENCE_HEADER, &length)))
        return hr;
    if (!e->length) make_header(e, *type);
    if (e->length) {
        hr = IMFMediaType_SetBlob(*type, &MF_MT_MPEG_SEQUENCE_HEADER, e->header, e->length);
        if (FAILED(hr)) {
            IMFMediaType_Release(*type);
            *type = NULL;
        }
    }
    return hr;
}

/* Wine 11 has no GetOutputStatus. Peek at most one encoded sample and hold
 * it until the caller's ProcessOutput supplies the actual destination. */
static void discard(struct encoder *e)
{
    if (e->pending.pSample) IMFSample_Release(e->pending.pSample);
    if (e->pending.pEvents) IMFCollection_Release(e->pending.pEvents);
    e->pending = (MFT_OUTPUT_DATA_BUFFER){0};
    e->status = 0;
    e->probe = FALSE;
}

static HRESULT WINAPI GetOutputStatus(IMFTransform *p, DWORD *flags)
{
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    if (!flags) return E_POINTER;
    *flags = 0;
    if (!e->pending.pSample && e->probe) {
        MFT_OUTPUT_STREAM_INFO info;
        HRESULT hr = IMFTransform_GetOutputStreamInfo(e->inner, 0, &info);
        if (FAILED(hr)) return hr;
        if (!info.cbSize || info.cbSize > 16777216) return MF_E_INVALIDMEDIATYPE;
        hr = make_sample(info.cbSize, &e->pending.pSample);
        if (SUCCEEDED(hr)) hr = IMFTransform_ProcessOutput(e->inner, 0, 1, &e->pending, &e->status);
        if (FAILED(hr)) {
            discard(e);
            if (hr != MF_E_TRANSFORM_NEED_MORE_INPUT) return hr;
            e->blocked = FALSE;
            return S_OK;
        }
        e->blocked = FALSE;
    }
    if (e->pending.pSample) *flags = MFT_OUTPUT_STATUS_SAMPLE_READY;
    return S_OK;
}

static HRESULT copy_sample(IMFSample *source, IMFSample *dest)
{
    IMFMediaBuffer *buffer;
    DWORD flags;
    LONGLONG time;
    HRESULT hr = IMFSample_GetBufferByIndex(dest, 0, &buffer);
    if (FAILED(hr)) return hr;
    hr = IMFSample_CopyToBuffer(source, buffer);
    IMFMediaBuffer_Release(buffer);
    if (FAILED(hr)) return hr;
    hr = IMFSample_CopyAllItems(source, (IMFAttributes *)dest);
    if (SUCCEEDED(hr) && SUCCEEDED(IMFSample_GetSampleFlags(source, &flags)))
        hr = IMFSample_SetSampleFlags(dest, flags);
    if (SUCCEEDED(hr) && SUCCEEDED(IMFSample_GetSampleTime(source, &time)))
        hr = IMFSample_SetSampleTime(dest, time);
    if (SUCCEEDED(hr) && SUCCEEDED(IMFSample_GetSampleDuration(source, &time)))
        hr = IMFSample_SetSampleDuration(dest, time);
    return hr;
}

FORWARD(SetOutputBounds, (IMFTransform *p, LONGLONG lo, LONGLONG hi), lo, hi)
FORWARD(ProcessEvent, (IMFTransform *p, DWORD id, IMFMediaEvent *event), id, event)

static HRESULT WINAPI SetInputType(IMFTransform *p, DWORD id, IMFMediaType *type, DWORD flags)
{
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    HRESULT hr = IMFTransform_SetInputType(e->inner, id, type, flags);
    if (SUCCEEDED(hr) && !(flags & MFT_SET_TYPE_TEST_ONLY)) {
        e->have_start = e->have_offset = e->draining = e->blocked = FALSE;
        discard(e);
        e->length = 0;
    }
    return hr;
}

static HRESULT WINAPI SetOutputType(IMFTransform *p, DWORD id, IMFMediaType *type, DWORD flags)
{
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    HRESULT hr = IMFTransform_SetOutputType(e->inner, id, type, flags);
    if (SUCCEEDED(hr) && !(flags & MFT_SET_TYPE_TEST_ONLY)) {
        e->have_start = e->have_offset = e->draining = e->blocked = FALSE;
        discard(e);
        e->length = 0;
    }
    return hr;
}

static HRESULT WINAPI GetInputStatus(IMFTransform *p, DWORD id, DWORD *flags)
{
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    if (!flags) return E_POINTER;
    *flags = 0;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    IMFMediaType *type;
    HRESULT hr = IMFTransform_GetInputCurrentType(e->inner, 0, &type);
    if (FAILED(hr)) return hr;
    IMFMediaType_Release(type);
    hr = IMFTransform_GetOutputCurrentType(e->inner, 0, &type);
    if (FAILED(hr)) return hr;
    IMFMediaType_Release(type);
    if (!e->blocked && !e->draining) *flags = MFT_INPUT_STATUS_ACCEPT_DATA;
    return S_OK;
}

static HRESULT WINAPI ProcessMessage(IMFTransform *p, MFT_MESSAGE_TYPE message, ULONG_PTR param)
{
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    if (message == MFT_MESSAGE_COMMAND_DRAIN || message == MFT_MESSAGE_COMMAND_FLUSH) {
        DWORD flags;
        HRESULT check = GetInputStatus(p, 0, &flags);
        if (FAILED(check)) return check;
    }
    HRESULT hr = IMFTransform_ProcessMessage(e->inner, message, param);
    if (SUCCEEDED(hr)) {
        if (message == MFT_MESSAGE_COMMAND_DRAIN) e->draining = e->probe = TRUE;
        if (message == MFT_MESSAGE_COMMAND_FLUSH) discard(e);
        if (message == MFT_MESSAGE_COMMAND_FLUSH || message == MFT_MESSAGE_NOTIFY_START_OF_STREAM)
            e->have_start = e->have_offset = e->draining = e->blocked = FALSE;
    }
    return hr;
}

static HRESULT WINAPI ProcessInput(IMFTransform *p, DWORD id, IMFSample *sample, DWORD flags)
{
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    if (!sample) return E_POINTER;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    if (flags) return E_INVALIDARG;
    if (e->draining) return MF_E_NOTACCEPTING;
    HRESULT hr = IMFTransform_ProcessInput(e->inner, id, sample, flags);
    if (hr == MF_E_NOTACCEPTING) e->blocked = TRUE;
    if (SUCCEEDED(hr)) {
        if (!e->have_start)
            e->have_start = SUCCEEDED(IMFSample_GetSampleTime(sample, &e->start));
        e->blocked = FALSE;
        e->probe = TRUE;
    }
    return hr;
}

/* GStreamer may shift its timestamps by hours to reserve room for frame
 * reordering. Keep the source clock and preserve the actual PTS deltas. */
static HRESULT restore_clock(struct encoder *e, IMFSample *sample)
{
    LONGLONG time;
    if (!e->have_start || FAILED(IMFSample_GetSampleTime(sample, &time))) return S_OK;
    if (!e->have_offset) {
        if (__builtin_sub_overflow(time, e->start, &e->offset)) return E_INVALIDARG;
        e->have_offset = TRUE;
    }
    if (__builtin_sub_overflow(time, e->offset, &time)) return E_INVALIDARG;
    return IMFSample_SetSampleTime(sample, time);
}

static HRESULT WINAPI ProcessOutput(IMFTransform *p, DWORD flags, DWORD count,
                                    MFT_OUTPUT_DATA_BUFFER *data, DWORD *status)
{
    struct encoder *e = encoder(p);
    LOCK_STREAM(e);
    if (!data || !status) return E_POINTER;
    if (flags || count != 1 || !data->pSample) return E_INVALIDARG;
    *status = data->dwStatus = 0;
    data->pEvents = NULL;
    if (e->pending.pSample) {
        HRESULT hr = copy_sample(e->pending.pSample, data->pSample);
        if (FAILED(hr)) return hr;
        data->dwStatus = e->pending.dwStatus;
        data->pEvents = e->pending.pEvents;
        e->pending.pEvents = NULL;
        *status = e->status;
        discard(e);
        e->probe = TRUE;
        return restore_clock(e, data->pSample);
    }
    HRESULT hr = IMFTransform_ProcessOutput(e->inner, flags, count, data, status);
    if (hr == MF_E_TRANSFORM_NEED_MORE_INPUT) e->probe = FALSE;
    if (SUCCEEDED(hr) || hr == MF_E_TRANSFORM_NEED_MORE_INPUT) e->blocked = FALSE;
    return SUCCEEDED(hr) ? restore_clock(e, data->pSample) : hr;
}

static IMFTransformVtbl transform_vtbl = {
    query, add_ref, release, GetStreamLimits, GetStreamCount, GetStreamIDs,
    GetInputStreamInfo, GetOutputStreamInfo, GetAttributes, GetInputStreamAttributes,
    GetOutputStreamAttributes, DeleteInputStream, AddInputStreams, GetInputAvailableType,
    GetOutputAvailableType, SetInputType, SetOutputType, GetInputCurrentType,
    GetOutputCurrentType, GetInputStatus, GetOutputStatus, SetOutputBounds, ProcessEvent,
    ProcessMessage, ProcessInput, ProcessOutput
};

static HRESULT WINAPI factory_query(IClassFactory *p, REFIID id, void **out)
{
    if (!out) return E_POINTER;
    *out = IsEqualIID(id, &IID_IUnknown) || IsEqualIID(id, &IID_IClassFactory) ? p : NULL;
    return *out ? S_OK : E_NOINTERFACE;
}

static ULONG WINAPI factory_add_ref(IClassFactory *p)
{
    (void)p;
    return 2;
}

static ULONG WINAPI factory_release(IClassFactory *p)
{
    (void)p;
    return 1;
}

static HRESULT WINAPI create(IClassFactory *p, IUnknown *outer, REFIID iid, void **out)
{
    (void)p;
    if (!out) return E_POINTER;
    *out = NULL;
    if (outer) return CLASS_E_NOAGGREGATION;
    struct encoder *e = calloc(1, sizeof(*e));
    if (!e) return E_OUTOFMEMORY;
    e->transform.lpVtbl = &transform_vtbl;
    e->codec.lpVtbl = &settings_vtbl;
    e->refs = 1;
    HRESULT hr = CoCreateInstance(&CLSID_WineH264Encoder, NULL, CLSCTX_INPROC_SERVER,
                                  &IID_IMFTransform, (void **)&e->inner);
    if (FAILED(hr)) {
        free(e);
        return hr;
    }
    InitializeCriticalSection(&e->lock);
    IMFTransform_QueryInterface(e->inner, &IID_ICodecAPI, (void **)&e->settings);
    hr = query(&e->transform, iid, out);
    release(&e->transform);
    return hr;
}

static HRESULT WINAPI lock_server(IClassFactory *p, BOOL lock)
{
    (void)p;
    (void)lock;
    return S_OK;
}

static IClassFactoryVtbl factory_vtbl = {
    factory_query, factory_add_ref, factory_release, create, lock_server
};
static IClassFactory factory = {&factory_vtbl};

__declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID clsid, REFIID id, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualCLSID(clsid, &CLSID_WinHarborH264)) return CLASS_E_CLASSNOTAVAILABLE;
    return factory_query(&factory, id, out);
}

__declspec(dllexport) HRESULT WINAPI DllCanUnloadNow(void)
{
    return S_FALSE;
}

static const CLSID *const encoder_id = &CLSID_WinHarborH264;
static const GUID *const category = &MFT_CATEGORY_VIDEO_ENCODER;
static WCHAR name[] = L"WinHarbor H.264 Encoder";
static const GUID *const major = &MFMediaType_Video;
static const GUID *const input_format = &MFVideoFormat_NV12, *const output_format = &MFVideoFormat_H264;
#include "register.h"
