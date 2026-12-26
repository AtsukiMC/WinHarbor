/* Raw AAC-LC access units for the Windows Media Foundation transform. */
#include <stdlib.h>
#include <string.h>
#include <voAAC.h>
#include <cmnMemory.h>

struct aac {
    VO_AUDIO_CODECAPI api;
    VO_MEM_OPERATOR memory;
    VO_HANDLE handle;
    unsigned bytes;
};

void aac_close(void *handle)
{
    struct aac *audio = handle;
    if (!audio) return;
    if (audio->handle) audio->api.Uninit(audio->handle);
    free(audio);
}

void *aac_open(unsigned rate, unsigned channels, unsigned bitrate)
{
    if ((rate != 44100 && rate != 48000) || (channels != 1 && channels != 2) ||
        bitrate < 16000 || bitrate > 320000) return NULL;

    struct aac *audio = calloc(1, sizeof(*audio));
    if (!audio) return NULL;
    audio->bytes = 1024 * channels * 2;
    audio->memory = (VO_MEM_OPERATOR){
        .Alloc = cmnMemAlloc, .Free = cmnMemFree, .Set = cmnMemSet,
        .Copy = cmnMemCopy, .Check = cmnMemCheck
    };
    VO_CODEC_INIT_USERDATA init = {.memflag = VO_IMF_USERMEMOPERATOR, .memData = &audio->memory};
    AACENC_PARAM params = {.sampleRate = rate, .nChannels = channels, .bitRate = bitrate, .adtsUsed = 0};
    if (voGetAACEncAPI(&audio->api) != VO_ERR_NONE ||
        audio->api.Init(&audio->handle, VO_AUDIO_CodingAAC, &init) != VO_ERR_NONE ||
        audio->api.SetParam(audio->handle, VO_PID_AAC_ENCPARAM, &params) != VO_ERR_NONE) {
        aac_close(audio);
        return NULL;
    }
    return audio;
}

int aac_frame(void *handle, const unsigned char *pcm, unsigned char *out, unsigned capacity)
{
    struct aac *audio = handle;
    if (!audio || !pcm || !out || !capacity) return -1;
    /* The encoder needs aligned, writable samples. A short caller buffer
     * must never be passed directly to the external codec. */
    short samples[2048];
    unsigned char packet[8192];
    memcpy(samples, pcm, audio->bytes);
    VO_CODECBUFFER input = {.Buffer = (unsigned char *)samples, .Length = audio->bytes};
    VO_CODECBUFFER output = {.Buffer = packet, .Length = sizeof(packet)};
    VO_AUDIO_OUTPUTINFO info = {0};
    if (audio->api.SetInputData(audio->handle, &input) != VO_ERR_NONE ||
        audio->api.GetOutputData(audio->handle, &output, &info) != VO_ERR_NONE ||
        !output.Length || output.Length > capacity || output.Length > sizeof(packet)) return -1;
    memcpy(out, packet, output.Length);
    return (int)output.Length;
}
