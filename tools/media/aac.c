/* Synchronous PCM to raw AAC-LC Media Foundation transform. Its class ID
 * is private to WinHarbor; no Windows-supplied codec is replaced. */
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mftransform.h>
#include <mferror.h>
#include "stream.h"

void *aac_open(unsigned rate, unsigned channels, unsigned bitrate);
int aac_frame(void *handle, const unsigned char *pcm, unsigned char *out, unsigned capacity);
void aac_close(void *handle);

DEFINE_GUID(CLSID_WinHarborAAC, 0xe4799763, 0xf670, 0x49b2, 0xb8, 0xc0, 0xd4, 0x87, 0xbf, 0xdd, 0x5b, 0xb9);
enum { FRAME = 1024, DELAY = 1600, RAW_LIMIT = 8192, PCM_LIMIT = 8388608 };

struct audio {
    IMFTransform iface;
    LONG refs;
    CRITICAL_SECTION lock;
    IMFAttributes *attributes;
    IMFMediaType *input, *output;
    UINT32 rate, channels, bitrate;
    void *handle;
    BYTE *pcm;
    DWORD capacity, offset, used;
    LONGLONG start;
    UINT64 frames;
    BOOL started, draining, sample_clock;
};

static struct audio *audio(IMFTransform *p)
{
    return CONTAINING_RECORD(p, struct audio, iface);
}

static void reset(struct audio *a)
{
    if (a->handle) aac_close(a->handle);
    a->handle = NULL;
    a->started = a->draining = FALSE;
    a->start = a->frames = a->offset = a->used = 0;
}

static ULONG WINAPI add_ref(IMFTransform *p)
{
    return InterlockedIncrement(&audio(p)->refs);
}

static ULONG WINAPI release(IMFTransform *p)
{
    struct audio *a = audio(p);
    ULONG n = InterlockedDecrement(&a->refs);
    if (!n) {
        reset(a);
        if (a->input) IMFMediaType_Release(a->input);
        if (a->output) IMFMediaType_Release(a->output);
        if (a->attributes) IMFAttributes_Release(a->attributes);
        free(a->pcm);
        DeleteCriticalSection(&a->lock);
        free(a);
    }
    return n;
}

static HRESULT WINAPI query(IMFTransform *p, REFIID id, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualIID(id, &IID_IUnknown) && !IsEqualIID(id, &IID_IMFTransform)) return E_NOINTERFACE;
    *out = p;
    add_ref(p);
    return S_OK;
}

static HRESULT WINAPI limits(IMFTransform *p, DWORD *a, DWORD *b, DWORD *c, DWORD *d)
{
    (void)p;
    if (!a || !b || !c || !d) return E_POINTER;
    *a = *b = *c = *d = 1;
    return S_OK;
}

static HRESULT WINAPI count(IMFTransform *p, DWORD *a, DWORD *b)
{
    (void)p;
    if (!a || !b) return E_POINTER;
    *a = *b = 1;
    return S_OK;
}

static HRESULT WINAPI ids(IMFTransform *p, DWORD a, DWORD *b, DWORD c, DWORD *d)
{
    (void)p; (void)a; (void)b; (void)c; (void)d;
    return E_NOTIMPL;
}

static HRESULT WINAPI input_info(IMFTransform *p, DWORD id, MFT_INPUT_STREAM_INFO *info)
{
    LOCK_STREAM(audio(p));
    if (!info) return E_POINTER;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    *info = (MFT_INPUT_STREAM_INFO){
        .dwFlags = MFT_INPUT_STREAM_WHOLE_SAMPLES | MFT_INPUT_STREAM_DOES_NOT_ADDREF,
        .cbSize = FRAME * 2 * (audio(p)->channels ? audio(p)->channels : 2)
    };
    return S_OK;
}

static HRESULT WINAPI output_info(IMFTransform *p, DWORD id, MFT_OUTPUT_STREAM_INFO *info)
{
    (void)p;
    if (!info) return E_POINTER;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    *info = (MFT_OUTPUT_STREAM_INFO){
        .dwFlags = MFT_OUTPUT_STREAM_WHOLE_SAMPLES | MFT_OUTPUT_STREAM_SINGLE_SAMPLE_PER_BUFFER,
        .cbSize = RAW_LIMIT
    };
    return S_OK;
}

static HRESULT WINAPI attributes(IMFTransform *p, IMFAttributes **out)
{
    if (!out) return E_POINTER;
    *out = audio(p)->attributes;
    IMFAttributes_AddRef(*out);
    return S_OK;
}

static HRESULT WINAPI stream_attributes(IMFTransform *p, DWORD id, IMFAttributes **out)
{
    (void)p; (void)id;
    if (out) *out = NULL;
    return E_NOTIMPL;
}

static HRESULT WINAPI remove_stream(IMFTransform *p, DWORD id)
{
    (void)p; (void)id;
    return E_NOTIMPL;
}

static HRESULT WINAPI add_streams(IMFTransform *p, DWORD n, DWORD *streams)
{
    (void)p; (void)n; (void)streams;
    return E_NOTIMPL;
}

static HRESULT copy_type(IMFMediaType *source, IMFMediaType **dest)
{
    if (!dest) return E_POINTER;
    *dest = NULL;
    if (!source) return MF_E_TRANSFORM_TYPE_NOT_SET;
    HRESULT hr = MFCreateMediaType(dest);
    if (FAILED(hr)) return hr;
    hr = IMFMediaType_CopyAllItems(source, (IMFAttributes *)*dest);
    if (FAILED(hr)) {
        IMFMediaType_Release(*dest);
        *dest = NULL;
    }
    return hr;
}

static HRESULT WINAPI input_type(IMFTransform *p, DWORD id, IMFMediaType **out)
{
    LOCK_STREAM(audio(p));
    return id ? MF_E_INVALIDSTREAMNUMBER : copy_type(audio(p)->input, out);
}

static HRESULT WINAPI output_type(IMFTransform *p, DWORD id, IMFMediaType **out)
{
    LOCK_STREAM(audio(p));
    return id ? MF_E_INVALIDSTREAMNUMBER : copy_type(audio(p)->output, out);
}

static UINT32 attr(IMFMediaType *type, const GUID *key, UINT32 fallback)
{
    UINT32 value;
    return SUCCEEDED(IMFMediaType_GetUINT32(type, key, &value)) ? value : fallback;
}

static HRESULT apply_fields(IMFMediaType *t, UINT32 rate, UINT32 channels, UINT32 bytes)
{
    /* HEAACWAVEINFO after WAVEFORMATEX, then AudioSpecificConfig for
     * AAC-LC with no SBR, a standard sampling frequency and one or two channels. */
    UINT32 profile = attr(t, &MF_MT_AAC_AUDIO_PROFILE_LEVEL_INDICATION, 0x29);
    UINT32 config = (2u << 11) | ((rate == 48000 ? 3u : 4u) << 7) | (channels << 3);
    BYTE data[14] = {0, 0, (BYTE)profile, (BYTE)(profile >> 8), 0, 0, 0, 0, 0, 0, 0, 0,
                     (BYTE)(config >> 8), (BYTE)config};
    HRESULT hr = IMFMediaType_SetGUID(t, &MF_MT_MAJOR_TYPE, &MFMediaType_Audio);
    if (SUCCEEDED(hr)) hr = IMFMediaType_SetGUID(t, &MF_MT_SUBTYPE, bytes ? &MFAudioFormat_AAC : &MFAudioFormat_PCM);
    if (SUCCEEDED(hr)) hr = IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
    if (SUCCEEDED(hr)) hr = IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_NUM_CHANNELS, channels);
    if (SUCCEEDED(hr)) hr = IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_SAMPLES_PER_SECOND, rate);
    if (SUCCEEDED(hr)) hr = IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_BLOCK_ALIGNMENT, bytes ? 1 : channels * 2);
    if (SUCCEEDED(hr)) hr = IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_AVG_BYTES_PER_SECOND,
                                                  bytes ? bytes : rate * channels * 2);
    if (SUCCEEDED(hr) && bytes) hr = IMFMediaType_SetUINT32(t, &MF_MT_AAC_PAYLOAD_TYPE, 0);
    if (SUCCEEDED(hr) && bytes) hr = IMFMediaType_SetUINT32(t, &MF_MT_AAC_AUDIO_PROFILE_LEVEL_INDICATION, profile);
    if (SUCCEEDED(hr) && bytes) hr = IMFMediaType_SetBlob(t, &MF_MT_USER_DATA, data, sizeof(data));
    return hr;
}

static HRESULT available(IMFTransform *p, DWORD id, DWORD index, IMFMediaType **out, BOOL encoded)
{
    static const UINT32 rates[] = {48000, 44100}, channels[] = {2, 1};
    static const UINT32 bitrates[] = {12000, 16000, 20000, 24000};
    struct audio *a = audio(p);
    LOCK_STREAM(a);
    if (!out) return E_POINTER;
    *out = NULL;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    /* vo-aacenc silently substitutes a lower bitrate above 160 kb/s
     * per channel. Advertise only the rates we can actually honor. */
    BOOL fixed = encoded ? !!a->input : !!a->output;
    UINT32 hz, ch;
    DWORD i;
    for (i = 0; i < ARRAYSIZE(rates) * ARRAYSIZE(channels); ++i) {
        hz = rates[i / ARRAYSIZE(channels)];
        ch = channels[i % ARRAYSIZE(channels)];
        if (fixed && (hz != a->rate || ch != a->channels)) continue;
        DWORD options = encoded ? ARRAYSIZE(bitrates) : 1;
        while (encoded && options && bitrates[options - 1] > 20000 * ch) --options;
        if (index < options) break;
        index -= options;
    }
    if (i == ARRAYSIZE(rates) * ARRAYSIZE(channels)) return MF_E_NO_MORE_TYPES;
    HRESULT hr = MFCreateMediaType(out);
    if (FAILED(hr)) return hr;
    hr = apply_fields(*out, hz, ch, encoded ? bitrates[index] : 0);
    if (FAILED(hr)) {
        IMFMediaType_Release(*out);
        *out = NULL;
    }
    return hr;
}

static HRESULT WINAPI available_input(IMFTransform *p, DWORD id, DWORD i, IMFMediaType **type)
{
    return available(p, id, i, type, FALSE);
}

static HRESULT WINAPI available_output(IMFTransform *p, DWORD id, DWORD i, IMFMediaType **type)
{
    return available(p, id, i, type, TRUE);
}

static HRESULT set_type(IMFTransform *p, DWORD id, IMFMediaType *type, DWORD flags, BOOL encoded)
{
    struct audio *a = audio(p);
    LOCK_STREAM(a);
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    if (flags & ~MFT_SET_TYPE_TEST_ONLY) return E_INVALIDARG;
    if (a->used) return MF_E_TRANSFORM_CANNOT_CHANGE_MEDIATYPE_WHILE_PROCESSING;
    IMFMediaType **target = encoded ? &a->output : &a->input;
    IMFMediaType *other = encoded ? a->input : a->output;
    if (!type) {
        if (!flags) {
            reset(a);
            if (*target) IMFMediaType_Release(*target);
            *target = NULL;
        }
        return S_OK;
    }
    GUID major, subtype;
    UINT32 rate = attr(type, &MF_MT_AUDIO_SAMPLES_PER_SECOND, 0);
    UINT32 ch = attr(type, &MF_MT_AUDIO_NUM_CHANNELS, 0);
    UINT32 bytes = encoded ? attr(type, &MF_MT_AUDIO_AVG_BYTES_PER_SECOND, 0) : 0;
    if (FAILED(IMFMediaType_GetGUID(type, &MF_MT_MAJOR_TYPE, &major)) ||
        FAILED(IMFMediaType_GetGUID(type, &MF_MT_SUBTYPE, &subtype)) ||
        !IsEqualGUID(&major, &MFMediaType_Audio) ||
        !IsEqualGUID(&subtype, encoded ? &MFAudioFormat_AAC : &MFAudioFormat_PCM) ||
        (rate != 44100 && rate != 48000) || (ch != 1 && ch != 2) ||
        attr(type, &MF_MT_AUDIO_BITS_PER_SAMPLE, encoded ? 16 : 0) != 16 ||
        (other && (rate != a->rate || ch != a->channels)) ||
        (encoded && (bytes < 8000 || bytes > 20000 * ch || attr(type, &MF_MT_AAC_PAYLOAD_TYPE, 0))) ||
        (!encoded && attr(type, &MF_MT_AUDIO_BLOCK_ALIGNMENT, 2 * ch) != 2 * ch))
        return MF_E_INVALIDMEDIATYPE;
    if (flags & MFT_SET_TYPE_TEST_ONLY) return S_OK;
    IMFMediaType *copy;
    HRESULT hr = copy_type(type, &copy);
    if (FAILED(hr)) return hr;
    hr = apply_fields(copy, rate, ch, bytes);
    if (FAILED(hr)) {
        IMFMediaType_Release(copy);
        return hr;
    }
    reset(a);
    if (*target) IMFMediaType_Release(*target);
    *target = copy;
    a->rate = rate;
    a->channels = ch;
    if (encoded) a->bitrate = bytes * 8;
    return S_OK;
}

static HRESULT WINAPI set_input(IMFTransform *p, DWORD id, IMFMediaType *t, DWORD flags)
{
    return set_type(p, id, t, flags, FALSE);
}

static HRESULT WINAPI set_output(IMFTransform *p, DWORD id, IMFMediaType *t, DWORD flags)
{
    return set_type(p, id, t, flags, TRUE);
}

static BOOL ready(const struct audio *a)
{
    return a->used && (a->draining || a->used >= (DELAY + FRAME) * a->channels * 2);
}

static HRESULT WINAPI input_status(IMFTransform *p, DWORD id, DWORD *flags)
{
    struct audio *a = audio(p);
    LOCK_STREAM(a);
    if (!flags) return E_POINTER;
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    if (!a->input || !a->output) return MF_E_TRANSFORM_TYPE_NOT_SET;
    *flags = !a->draining && !ready(a) ? MFT_INPUT_STATUS_ACCEPT_DATA : 0;
    return S_OK;
}

static HRESULT WINAPI output_status(IMFTransform *p, DWORD *flags)
{
    LOCK_STREAM(audio(p));
    if (!flags) return E_POINTER;
    *flags = ready(audio(p)) ? MFT_OUTPUT_STATUS_SAMPLE_READY : 0;
    return S_OK;
}

static HRESULT WINAPI bounds(IMFTransform *p, LONGLONG lo, LONGLONG hi)
{
    (void)p; (void)lo; (void)hi;
    return E_NOTIMPL;
}

static HRESULT WINAPI event(IMFTransform *p, DWORD id, IMFMediaEvent *e)
{
    (void)p; (void)id; (void)e;
    return E_NOTIMPL;
}

static HRESULT WINAPI message(IMFTransform *p, MFT_MESSAGE_TYPE msg, ULONG_PTR data)
{
    struct audio *a = audio(p);
    LOCK_STREAM(a);
    (void)data;
    switch (msg) {
    case MFT_MESSAGE_COMMAND_DRAIN:
        a->draining = TRUE;
        break;
    case MFT_MESSAGE_COMMAND_FLUSH:
    case MFT_MESSAGE_NOTIFY_END_STREAMING:
        reset(a);
        break;
    case MFT_MESSAGE_NOTIFY_START_OF_STREAM:
        if (a->draining) reset(a);
        break;
    case MFT_MESSAGE_SET_D3D_MANAGER:
        return E_NOTIMPL;
    default:
        break;
    }
    return S_OK;
}

static HRESULT WINAPI input(IMFTransform *p, DWORD id, IMFSample *sample, DWORD flags)
{
    struct audio *a = audio(p);
    LOCK_STREAM(a);
    if (id) return MF_E_INVALIDSTREAMNUMBER;
    if (!sample) return E_POINTER;
    if (flags) return E_INVALIDARG;
    if (!a->input || !a->output) return MF_E_TRANSFORM_TYPE_NOT_SET;
    if (a->draining || ready(a)) return MF_E_NOTACCEPTING;
    IMFMediaBuffer *buffer;
    HRESULT hr = IMFSample_ConvertToContiguousBuffer(sample, &buffer);
    if (FAILED(hr)) return hr;
    DWORD length;
    BYTE *data;
    hr = IMFMediaBuffer_Lock(buffer, &data, NULL, &length);
    if (SUCCEEDED(hr)) {
        if (length % (a->channels * 2) || length > PCM_LIMIT - a->used) hr = E_INVALIDARG;
        if (SUCCEEDED(hr) && length + a->used > a->capacity) {
            BYTE *expanded = realloc(a->pcm, length + a->used);
            if (!expanded) hr = E_OUTOFMEMORY;
            else {
                a->pcm = expanded;
                a->capacity = length + a->used;
            }
        }
        if (SUCCEEDED(hr) && length) {
            if (!a->started) {
                if (FAILED(IMFSample_GetSampleTime(sample, &a->start))) a->start = 0;
                /* Some muxers pass audio sample indices instead of 100 ns
                 * ticks. Only mirror this clock on an exact PCM match. */
                LONGLONG duration;
                a->sample_clock = SUCCEEDED(IMFSample_GetSampleDuration(sample, &duration)) &&
                                  duration == length / (2 * a->channels);
                a->started = TRUE;
            }
            if (a->used && a->offset) memmove(a->pcm, a->pcm + a->offset, a->used);
            a->offset = 0;
            memcpy(a->pcm + a->used, data, length);
            a->used += length;
        }
        IMFMediaBuffer_Unlock(buffer);
    }
    IMFMediaBuffer_Release(buffer);
    return hr;
}

static LONGLONG clock_ticks(const struct audio *a, UINT64 frames)
{
    return a->sample_clock ? (LONGLONG)frames : (LONGLONG)(frames * 10000000 / a->rate);
}

/* vo-aacenc's MDCT introduces 1600 samples of delay. Prepend 448 silent
 * samples to align the first real sample with an AAC packet boundary.
 * Discard the priming packets; the caller's queue then always starts at
 * the next output timestamp. Drain with silence so the tail is preserved. */
static int encode(struct audio *a, BYTE *data, DWORD capacity)
{
    DWORD stride = 2 * a->channels;
    int start = DELAY;
    if (!a->handle) {
        a->handle = aac_open(a->rate, a->channels, a->bitrate);
        if (!a->handle) return -1;
        start -= 2 * FRAME;
    }
    for (;; start += FRAME) {
        BYTE pcm[FRAME * 4] = {0};
        DWORD pad = start < 0 ? -start * stride : 0;
        DWORD skip = start > 0 ? start * stride : 0;
        if (skip < a->used)
            memcpy(pcm + pad, a->pcm + a->offset + skip, min(FRAME * stride - pad, a->used - skip));
        /* Warm the window selector with the initial block. Otherwise a
         * sharp onset can be lost in the discarded short-window overlap. */
        if (pad && aac_frame(a->handle, pcm, data, capacity) <= 0) return -1;
        int written = aac_frame(a->handle, pcm, data, capacity);
        if (written <= 0 || start == DELAY) return written;
    }
}

static HRESULT WINAPI output(IMFTransform *p, DWORD flags, DWORD n,
                             MFT_OUTPUT_DATA_BUFFER *dest, DWORD *status)
{
    struct audio *a = audio(p);
    LOCK_STREAM(a);
    if (!dest || !status) return E_POINTER;
    if (flags || n != 1 || !dest->pSample) return E_INVALIDARG;
    if (!a->input || !a->output) return MF_E_TRANSFORM_TYPE_NOT_SET;
    *status = dest->dwStatus = 0;
    dest->pEvents = NULL;
    if (!ready(a)) return MF_E_TRANSFORM_NEED_MORE_INPUT;
    IMFMediaBuffer *buffer;
    HRESULT hr = IMFSample_GetBufferByIndex(dest->pSample, 0, &buffer);
    if (FAILED(hr)) return hr;
    BYTE *data;
    DWORD cap;
    hr = IMFMediaBuffer_Lock(buffer, &data, &cap, NULL);
    if (SUCCEEDED(hr)) {
        DWORD bytes = FRAME * 2 * a->channels;
        DWORD consume = min(bytes, a->used);
        int written = cap >= RAW_LIMIT ? encode(a, data, cap) : 0;
        IMFMediaBuffer_Unlock(buffer);
        if (cap < RAW_LIMIT) hr = MF_E_BUFFERTOOSMALL;
        else if (written <= 0 || (DWORD)written > cap) hr = E_FAIL;
        else hr = IMFMediaBuffer_SetCurrentLength(buffer, written);
        UINT64 next = a->frames + consume / (2 * a->channels);
        LONGLONG t = clock_ticks(a, a->frames);
        LONGLONG pts;
        if (SUCCEEDED(hr) && __builtin_add_overflow(a->start, t, &pts)) hr = E_INVALIDARG;
        if (SUCCEEDED(hr)) hr = IMFSample_SetSampleTime(dest->pSample, pts);
        if (SUCCEEDED(hr)) hr = IMFSample_SetSampleDuration(dest->pSample, clock_ticks(a, next) - t);
        if (SUCCEEDED(hr)) {
            a->frames = next;
            a->used -= consume;
            a->offset += consume;
            if (ready(a)) dest->dwStatus = MFT_OUTPUT_DATA_BUFFER_INCOMPLETE;
        }
    }
    IMFMediaBuffer_Release(buffer);
    return hr;
}

static IMFTransformVtbl vtbl = {
    query, add_ref, release, limits, count, ids, input_info, output_info, attributes,
    stream_attributes, stream_attributes, remove_stream, add_streams,
    available_input, available_output, set_input, set_output, input_type, output_type,
    input_status, output_status, bounds, event, message, input, output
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
    struct audio *a = calloc(1, sizeof(*a));
    if (!a) return E_OUTOFMEMORY;
    a->iface.lpVtbl = &vtbl;
    a->refs = 1;
    InitializeCriticalSection(&a->lock);
    HRESULT hr = MFCreateAttributes(&a->attributes, 1);
    if (SUCCEEDED(hr)) hr = query(&a->iface, iid, out);
    release(&a->iface);
    return hr;
}

static HRESULT WINAPI lock_server(IClassFactory *p, BOOL lock)
{
    (void)p; (void)lock;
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
    if (!IsEqualCLSID(clsid, &CLSID_WinHarborAAC)) return CLASS_E_CLASSNOTAVAILABLE;
    return factory_query(&factory, id, out);
}

__declspec(dllexport) HRESULT WINAPI DllCanUnloadNow(void)
{
    return S_FALSE;
}

static const CLSID *const encoder_id = &CLSID_WinHarborAAC;
static const GUID *const category = &MFT_CATEGORY_AUDIO_ENCODER;
static WCHAR name[] = L"WinHarbor AAC-LC Encoder";
static const GUID *const major = &MFMediaType_Audio;
static const GUID *const input_format = &MFAudioFormat_PCM, *const output_format = &MFAudioFormat_AAC;
#include "register.h"
