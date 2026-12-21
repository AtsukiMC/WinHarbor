/* Inspect the shaped glyphs that DirectWrite actually draws after fallback.
 * A font appearing in the collection does not prove that Japanese renders. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <dwrite.h>
#include <stdio.h>
#include <wchar.h>

static const WCHAR *families[] = {
    L"MS UI Gothic", L"MS Gothic", L"ＭＳ Ｐゴシック", L"Meiryo UI", L"Yu Gothic UI",
    L"Segoe UI", L"Arial", L"Tahoma", L"Consolas", L"MS Mincho", L"Noto Sans CJK JP", L"IPAGothic",
};
static const WCHAR example[] = L"日本語の表示　設定を開く　カタカナ　資料 １２３　123.45 MB/s";
enum { WIDTH = 1130, ROW = 40, HEIGHT = ROW * ARRAYSIZE(families) };

typedef struct {
    IDWriteBitmapRenderTarget *target;
    IDWriteRenderingParams *params;
    UINT32 glyphs, missing;
} line_metrics;

/* This single renderer is static and lives until process exit. */
static ULONG WINAPI fixed_ref(IDWriteTextRenderer *self) {
    (void)self;
    return 1;
}

static HRESULT WINAPI query(IDWriteTextRenderer *self, REFIID iid, void **out) {
    *out = NULL;
    if (!IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &IID_IDWriteTextRenderer) &&
        !IsEqualIID(iid, &IID_IDWritePixelSnapping)) return E_NOINTERFACE;
    *out = self;
    fixed_ref(self);
    return S_OK;
}

static HRESULT WINAPI snapping(IDWriteTextRenderer *self, void *context, BOOL *disabled) {
    (void)self; (void)context;
    *disabled = TRUE;
    return S_OK;
}

static HRESULT WINAPI matrix(IDWriteTextRenderer *self, void *context, DWRITE_MATRIX *value) {
    (void)self; (void)context;
    *value = (DWRITE_MATRIX){1, 0, 0, 1, 0, 0};
    return S_OK;
}

static HRESULT WINAPI scale(IDWriteTextRenderer *self, void *context, FLOAT *value) {
    (void)self; (void)context;
    *value = 1.0f;
    return S_OK;
}

static HRESULT WINAPI glyphs(IDWriteTextRenderer *self, void *context, FLOAT x, FLOAT y,
                            DWRITE_MEASURING_MODE mode, const DWRITE_GLYPH_RUN *run,
                            const DWRITE_GLYPH_RUN_DESCRIPTION *description, IUnknown *effect) {
    (void)self; (void)description; (void)effect;
    line_metrics *line = context;
    line->glyphs += run->glyphCount;
    for (UINT32 i = 0; i < run->glyphCount; i++)
        if (!run->glyphIndices[i] || run->glyphIndices[i] == 0xffff) line->missing++;
    return IDWriteBitmapRenderTarget_DrawGlyphRun(line->target, x, y, mode, run, line->params, RGB(0, 0, 0), NULL);
}

static HRESULT WINAPI underline(IDWriteTextRenderer *self, void *context, FLOAT x, FLOAT y,
                               const DWRITE_UNDERLINE *style, IUnknown *effect) {
    (void)self; (void)context; (void)x; (void)y; (void)style; (void)effect;
    return E_NOTIMPL;
}

static HRESULT WINAPI strike(IDWriteTextRenderer *self, void *context, FLOAT x, FLOAT y,
                            const DWRITE_STRIKETHROUGH *style, IUnknown *effect) {
    (void)self; (void)context; (void)x; (void)y; (void)style; (void)effect;
    return E_NOTIMPL;
}

static HRESULT WINAPI object(IDWriteTextRenderer *self, void *context, FLOAT x, FLOAT y,
                            IDWriteInlineObject *value, BOOL sideways, BOOL rtl, IUnknown *effect) {
    (void)self; (void)context; (void)x; (void)y; (void)value; (void)sideways; (void)rtl; (void)effect;
    return E_NOTIMPL;
}

static IDWriteTextRendererVtbl methods = {
    query, fixed_ref, fixed_ref, snapping, matrix, scale, glyphs, underline, strike, object,
};
static IDWriteTextRenderer renderer = {&methods};

#define CHECK(expression) do { \
    HRESULT hr = (expression); \
    if (FAILED(hr)) { printf("Error at %d: %08lx\n", __LINE__, (unsigned long)hr); return 1; } \
} while (0)

int wmain(void) {
    IDWriteFactory *factory;
    IDWriteGdiInterop *gdi;
    line_metrics line = {0};
    CHECK(DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, &IID_IDWriteFactory, (IUnknown **)&factory));
    CHECK(IDWriteFactory_GetGdiInterop(factory, &gdi));
    CHECK(IDWriteGdiInterop_CreateBitmapRenderTarget(gdi, NULL, WIDTH, HEIGHT, &line.target));
    CHECK(IDWriteBitmapRenderTarget_SetPixelsPerDip(line.target, 1.0f));
    CHECK(IDWriteFactory_CreateRenderingParams(factory, &line.params));
    HDC dc = IDWriteBitmapRenderTarget_GetMemoryDC(line.target);
    PatBlt(dc, 0, 0, WIDTH, HEIGHT, WHITENESS);
    for (unsigned i = 0; i < ARRAYSIZE(families); ++i) {
        IDWriteTextFormat *format;
        IDWriteTextLayout *layout;
        DWRITE_TEXT_METRICS metrics;
        CHECK(IDWriteFactory_CreateTextFormat(factory, families[i], NULL, DWRITE_FONT_WEIGHT_NORMAL,
              DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 20, L"ja-JP", &format));
        CHECK(IDWriteFactory_CreateTextLayout(factory, families[i], wcslen(families[i]), format, 260, ROW, &layout));
        CHECK(IDWriteTextLayout_Draw(layout, &line, &renderer, 8, i * ROW + 4));
        IDWriteTextLayout_Release(layout);
        line.glyphs = line.missing = 0;
        CHECK(IDWriteFactory_CreateTextLayout(factory, example, ARRAYSIZE(example) - 1, format, WIDTH - 280, ROW, &layout));
        CHECK(IDWriteTextLayout_Draw(layout, &line, &renderer, 280, i * ROW + 4));
        CHECK(IDWriteTextLayout_GetMetrics(layout, &metrics));
        printf("Row %u %u %u %.2f %.2f\n", i, line.glyphs, line.missing, metrics.width, metrics.height);
        IDWriteTextLayout_Release(layout);
        IDWriteTextFormat_Release(format);
    }
    GdiFlush();
    BITMAP bitmap;
    if (!GetObjectW(GetCurrentObject(dc, OBJ_BITMAP), sizeof(bitmap), &bitmap) || !bitmap.bmBits ||
        bitmap.bmBitsPixel != 32 || bitmap.bmWidthBytes != WIDTH * 4 || bitmap.bmHeight != HEIGHT) return 2;
    HANDLE file = CreateFileW(L"directwrite.bgrx", GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    DWORD size;
    if (file == INVALID_HANDLE_VALUE ||
        !WriteFile(file, bitmap.bmBits, WIDTH * HEIGHT * 4, &size, NULL) || size != WIDTH * HEIGHT * 4) return 3;
    CloseHandle(file);
    IDWriteRenderingParams_Release(line.params);
    IDWriteBitmapRenderTarget_Release(line.target);
    IDWriteGdiInterop_Release(gdi);
    IDWriteFactory_Release(factory);
    return 0;
}
