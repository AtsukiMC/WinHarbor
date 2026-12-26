/* Exercise the Windows Media Foundation entry points used by desktop
 * software. Run from an empty output directory inside a test prefix. */
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mftransform.h>
#include <mferror.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

DEFINE_GUID(video_id, 0x137a320d, 0x5a2f, 0x4903, 0xb9, 0x54, 0xd8, 0x69, 0x88, 0x5e, 0x7f, 0x49);
DEFINE_GUID(audio_id, 0xe4799763, 0xf670, 0x49b2, 0xb8, 0xc0, 0xd4, 0x87, 0xbf, 0xdd, 0x5b, 0xb9);

enum {
    WIDTH = 640, HEIGHT = 360, FPS = 30, FRAMES = 48, RATE = 48000, AUDIO_SAMPLES = RATE / FPS,
    TICKS = 10000000, START = 1234567
};
enum track { VIDEO, AUDIO_TICKS, AUDIO_INDICES };
#define CHECK(call) do { HRESULT hr_ = (call); if (FAILED(hr_)) { \
    fprintf(stderr, "%d: %s failed (%08lx)\n", __LINE__, #call, hr_); exit(1); } } while (0)
#define REQUIRE(expr) do { if (!(expr)) { \
    fprintf(stderr, "%d: %s failed\n", __LINE__, #expr); exit(1); } } while (0)

static IMFTransform *activate(BOOL video)
{
    MFT_REGISTER_TYPE_INFO in = {MFMediaType_Audio, MFAudioFormat_PCM};
    MFT_REGISTER_TYPE_INFO out = {MFMediaType_Audio, MFAudioFormat_AAC};
    IMFTransform *encoder = NULL;
    UINT32 count;
    if (video) {
        IMFActivate **items;
        in = (MFT_REGISTER_TYPE_INFO){MFMediaType_Video, MFVideoFormat_NV12};
        out = (MFT_REGISTER_TYPE_INFO){MFMediaType_Video, MFVideoFormat_H264};
        CHECK(MFTEnumEx(MFT_CATEGORY_VIDEO_ENCODER, MFT_ENUM_FLAG_SYNCMFT, &in, &out, &items, &count));
        for (UINT32 i = 0; i < count; ++i) {
            CLSID id;
            CHECK(IMFActivate_GetGUID(items[i], &MFT_TRANSFORM_CLSID_Attribute, &id));
            if (IsEqualCLSID(&id, &video_id)) {
                REQUIRE(!encoder);
                CHECK(IMFActivate_ActivateObject(items[i], &IID_IMFTransform, (void **)&encoder));
            }
            IMFActivate_Release(items[i]);
        }
        CoTaskMemFree(items);
    } else {
        CLSID *ids;
        CHECK(MFTEnum(MFT_CATEGORY_AUDIO_ENCODER, 0, &in, &out, NULL, &ids, &count));
        for (UINT32 i = 0; i < count; ++i) {
            if (IsEqualCLSID(&ids[i], &audio_id)) {
                REQUIRE(!encoder);
                CHECK(CoCreateInstance(&ids[i], NULL, CLSCTX_INPROC_SERVER, &IID_IMFTransform,
                                       (void **)&encoder));
            }
        }
        CoTaskMemFree(ids);
    }
    REQUIRE(encoder);
    return encoder;
}

static IMFMediaType *format(BOOL video, BOOL encoded)
{
    IMFMediaType *t;
    CHECK(MFCreateMediaType(&t));
    if (video) {
        CHECK(IMFMediaType_SetGUID(t, &MF_MT_MAJOR_TYPE, &MFMediaType_Video));
        CHECK(IMFMediaType_SetGUID(t, &MF_MT_SUBTYPE, encoded ? &MFVideoFormat_H264 : &MFVideoFormat_NV12));
        CHECK(IMFMediaType_SetUINT64(t, &MF_MT_FRAME_SIZE, ((UINT64)WIDTH << 32) | HEIGHT));
        CHECK(IMFMediaType_SetUINT64(t, &MF_MT_FRAME_RATE, ((UINT64)FPS << 32) | 1));
        CHECK(IMFMediaType_SetUINT64(t, &MF_MT_PIXEL_ASPECT_RATIO, ((UINT64)1 << 32) | 1));
        CHECK(IMFMediaType_SetUINT32(t, &MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive));
        if (encoded) {
            CHECK(IMFMediaType_SetUINT32(t, &MF_MT_AVG_BITRATE, 1000000));
            CHECK(IMFMediaType_SetUINT32(t, &MF_MT_MPEG2_PROFILE, 77));
        }
    } else {
        CHECK(IMFMediaType_SetGUID(t, &MF_MT_MAJOR_TYPE, &MFMediaType_Audio));
        CHECK(IMFMediaType_SetGUID(t, &MF_MT_SUBTYPE, encoded ? &MFAudioFormat_AAC : &MFAudioFormat_PCM));
        CHECK(IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_SAMPLES_PER_SECOND, RATE));
        CHECK(IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_NUM_CHANNELS, 2));
        CHECK(IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_BITS_PER_SAMPLE, 16));
        CHECK(IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_AVG_BYTES_PER_SECOND, encoded ? 24000 : RATE * 4));
    }
    return t;
}

static void configure(IMFTransform *encoder, BOOL video)
{
    IMFMediaType *in = format(video, FALSE), *out = format(video, TRUE), *current;
    DWORD status;
    REQUIRE(IMFTransform_GetInputStatus(encoder, 1, &status) == MF_E_INVALIDSTREAMNUMBER);
    REQUIRE(IMFTransform_GetInputStatus(encoder, 0, NULL) == E_POINTER);
    REQUIRE(IMFTransform_GetInputStatus(encoder, 0, &status) == MF_E_TRANSFORM_TYPE_NOT_SET);
    if (!video) {
        CHECK(IMFMediaType_SetUINT32(in, &MF_MT_AUDIO_BITS_PER_SAMPLE, 8));
        REQUIRE(IMFTransform_SetInputType(encoder, 0, in, MFT_SET_TYPE_TEST_ONLY) == MF_E_INVALIDMEDIATYPE);
        CHECK(IMFMediaType_SetUINT32(in, &MF_MT_AUDIO_BITS_PER_SAMPLE, 16));
    }
    CHECK(IMFTransform_SetOutputType(encoder, 0, out, 0));
    CHECK(IMFTransform_SetInputType(encoder, 0, in, 0));
    IMFMediaType_Release(in);
    IMFMediaType_Release(out);
    CHECK(IMFTransform_GetOutputCurrentType(encoder, 0, &current));
    BYTE bytes[4096];
    UINT32 size;
    if (video) {
        CHECK(IMFMediaType_GetBlob(current, &MF_MT_MPEG_SEQUENCE_HEADER, bytes, sizeof(bytes), &size));
        REQUIRE(size > 10 && !memcmp(bytes, "\0\0\0\1", 4) && (bytes[4] & 31) == 7);
        BOOL pps = FALSE;
        for (UINT32 i = 5; i + 5 < size; ++i)
            if (!memcmp(bytes + i, "\0\0\0\1", 4) && (bytes[i + 4] & 31) == 8) pps = TRUE;
        REQUIRE(pps);
    } else {
        CHECK(IMFMediaType_GetBlob(current, &MF_MT_USER_DATA, bytes, sizeof(bytes), &size));
        REQUIRE(size == 14 && !bytes[0] && !bytes[1] && bytes[12] == 0x11 && bytes[13] == 0x90);
    }
    IMFMediaType_Release(current);
}

static IMFSample *sample(DWORD size)
{
    IMFSample *s;
    IMFMediaBuffer *buffer;
    CHECK(MFCreateSample(&s));
    CHECK(MFCreateMemoryBuffer(size, &buffer));
    CHECK(IMFSample_AddBuffer(s, buffer));
    IMFMediaBuffer_Release(buffer);
    return s;
}

static IMFSample *source(enum track track, unsigned frame)
{
    BOOL video = track == VIDEO;
    DWORD size = video ? WIDTH * HEIGHT * 3 / 2 : AUDIO_SAMPLES * 4;
    IMFSample *s = sample(size);
    IMFMediaBuffer *b;
    BYTE *data;
    CHECK(IMFSample_GetBufferByIndex(s, 0, &b));
    CHECK(IMFMediaBuffer_Lock(b, &data, NULL, NULL));
    if (video) {
        memset(data, 16 + 4 * frame, WIDTH * HEIGHT);
        memset(data + WIDTH * HEIGHT, 128, WIDTH * HEIGHT / 2);
    } else {
        short *pcm = (short *)data;
        for (unsigned i = 0; i < AUDIO_SAMPLES; ++i) {
            double phase = 6.283185307179586 * (frame * AUDIO_SAMPLES + i) / RATE;
            pcm[2 * i] = (short)(12000 * sin(440 * phase));
            pcm[2 * i + 1] = (short)(12000 * sin(660 * phase));
        }
    }
    CHECK(IMFMediaBuffer_Unlock(b));
    CHECK(IMFMediaBuffer_SetCurrentLength(b, size));
    IMFMediaBuffer_Release(b);
    LONGLONG clock = track == AUDIO_INDICES ? RATE : TICKS;
    CHECK(IMFSample_SetSampleTime(s, START + frame * clock / FPS));
    CHECK(IMFSample_SetSampleDuration(s, (frame + 1) * clock / FPS - frame * clock / FPS));
    return s;
}

static void save(FILE *file, enum track track, unsigned packet, IMFSample *s, BOOL seen[FRAMES])
{
    IMFMediaBuffer *buffer;
    BYTE *data;
    DWORD size;
    CHECK(IMFSample_ConvertToContiguousBuffer(s, &buffer));
    CHECK(IMFMediaBuffer_Lock(buffer, &data, NULL, &size));
    REQUIRE(size > 2);
    LONGLONG time, duration;
    CHECK(IMFSample_GetSampleTime(s, &time));
    CHECK(IMFSample_GetSampleDuration(s, &duration));
    REQUIRE(time >= START);
    time -= START;
    if (track == VIDEO) {
        /* B frames can change packet order. Each input timestamp must still
         * occur exactly once, on the source clock, not GStreamer's offset. */
        REQUIRE(time < FRAMES * TICKS / FPS);
        unsigned frame = (unsigned)((time * FPS + TICKS / 2) / TICKS);
        REQUIRE(frame < FRAMES && !seen[frame]);
        seen[frame] = TRUE;
        REQUIRE(llabs(time - (LONGLONG)frame * TICKS / FPS) <= 1);
        REQUIRE(llabs(duration - TICKS / FPS) <= 1);
    } else {
        LONGLONG clock = track == AUDIO_INDICES ? RATE : TICKS;
        REQUIRE(time == packet * 1024 * clock / RATE);
        REQUIRE(time + duration == (packet + 1) * 1024 * clock / RATE);
        /* Only the fixture adds ADTS so ffprobe can read the raw AAC packets. */
        DWORD length = size + 7;
        REQUIRE(length < 8192 && !(data[0] == 0xff && (data[1] & 0xf0) == 0xf0));
        BYTE header[7] = {0xff, 0xf1, 0x4c, 0x80 | (length >> 11), length >> 3,
                          ((length & 7) << 5) | 31, 0xfc};
        REQUIRE(fwrite(header, 1, sizeof(header), file) == sizeof(header));
    }
    REQUIRE(fwrite(data, 1, size, file) == size);
    CHECK(IMFMediaBuffer_Unlock(buffer));
    IMFMediaBuffer_Release(buffer);
}

static void encode(enum track track, const char *filename)
{
    BOOL video = track == VIDEO, seen[FRAMES] = {0};
    IMFTransform *m = activate(video);
    configure(m, video);
    MFT_OUTPUT_STREAM_INFO info;
    CHECK(IMFTransform_GetOutputStreamInfo(m, 0, &info));
    REQUIRE(info.cbSize && info.cbSize <= 16777216);
    CHECK(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0));
    CHECK(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0));
    FILE *file = fopen(filename, "wb");
    REQUIRE(file);
    unsigned packets = 0;
    unsigned expected = video ? FRAMES : (FRAMES * AUDIO_SAMPLES / 1024);
    for (unsigned i = 0; i <= FRAMES; ++i) {
        DWORD status;
        if (i < FRAMES) {
            CHECK(IMFTransform_GetInputStatus(m, 0, &status));
            REQUIRE(status == MFT_INPUT_STATUS_ACCEPT_DATA);
            IMFSample *frame = source(track, i);
            CHECK(IMFTransform_ProcessInput(m, 0, frame, 0));
            IMFSample_Release(frame);
        } else {
            CHECK(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_END_OF_STREAM, 0));
            CHECK(IMFTransform_ProcessMessage(m, MFT_MESSAGE_COMMAND_DRAIN, 0));
            CHECK(IMFTransform_GetInputStatus(m, 0, &status));
            REQUIRE(!status);
        }
        for (;;) {
            DWORD again;
            CHECK(IMFTransform_GetOutputStatus(m, &status));
            CHECK(IMFTransform_GetOutputStatus(m, &again));
            REQUIRE(again == status);
            if (!(status & MFT_OUTPUT_STATUS_SAMPLE_READY)) break;
            REQUIRE(packets < expected);
            MFT_OUTPUT_DATA_BUFFER output = {.pSample = sample(info.cbSize)};
            CHECK(IMFTransform_ProcessOutput(m, 0, 1, &output, &status));
            save(file, track, packets++, output.pSample, seen);
            IMFSample_Release(output.pSample);
            if (output.pEvents) IMFCollection_Release(output.pEvents);
        }
    }
    REQUIRE(packets == expected);
    REQUIRE(!fclose(file));
    CHECK(IMFTransform_ProcessMessage(m, MFT_MESSAGE_COMMAND_FLUSH, 0));
    CHECK(IMFTransform_ProcessMessage(m, MFT_MESSAGE_NOTIFY_END_STREAMING, 0));
    IMFTransform_Release(m);
    printf("%s: %u packets\n", filename, packets);
}

int main(void)
{
    CHECK(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    CHECK(MFStartup(MF_VERSION, MFSTARTUP_FULL));
    encode(AUDIO_TICKS, "audio.aac");
    encode(AUDIO_INDICES, "indices.aac");
    encode(VIDEO, "video.h264");
    CHECK(MFShutdown());
    CoUninitialize();
    return 0;
}
