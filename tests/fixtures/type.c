/* Exercise the GDI text path used by classic Windows programs. Dump pixels
 * from a device-independent bitmap and font metrics for regression checks. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

static const wchar_t *names[] = {
    L"MS Shell Dlg", L"MS Shell Dlg 2", L"MS UI Gothic", L"MS PGothic", L"ＭＳ Ｐゴシック",
    L"MS Gothic", L"ＭＳ ゴシック", L"Meiryo UI", L"Yu Gothic UI", L"Segoe UI", L"Tahoma",
    L"Arial", L"Consolas", L"MS Mincho", L"Noto Sans CJK JP", L"BIZ UDPGothic",
};
static const wchar_t sample[] = L"日本語の表示　設定を開く　ファイル名：資料 １２３　123.45 MB/s";
static const wchar_t japanese[] = L"日本語設定開資料カタカナひらがな";
enum { WIDTH = 1400, ROW = 46, HEIGHT = ROW * ARRAYSIZE(names), EXAMPLE_X = 320 };

static int text(HDC dc, const wchar_t *name, int row, int height) {
    HFONT font = CreateFontW(-height, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                             OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, DEFAULT_QUALITY,
                             DEFAULT_PITCH, name);
    if (!font) return 10;
    HGDIOBJ old = SelectObject(dc, font);
    TEXTMETRICW metric;
    WORD glyphs[ARRAYSIZE(japanese)];
    SIZE extent;
    if (!GetTextMetricsW(dc, &metric) ||
        GetGlyphIndicesW(dc, japanese, ARRAYSIZE(japanese) - 1, glyphs, GGI_MARK_NONEXISTING_GLYPHS) == GDI_ERROR ||
        !GetTextExtentPoint32W(dc, sample, ARRAYSIZE(sample) - 1, &extent)) return 11;
    int missing = 0;
    for (unsigned int i = 0; i < ARRAYSIZE(japanese) - 1; ++i)
        missing += glyphs[i] == 0xffff || glyphs[i] == 0;
    if (!TextOutW(dc, 8, row * ROW + 5, name, (int)wcslen(name)) ||
        !TextOutW(dc, EXAMPLE_X, row * ROW + 5, sample, ARRAYSIZE(sample) - 1)) return 12;
    printf("%d %ld %ld %ld %d\n", row, metric.tmHeight, metric.tmAscent, extent.cx, missing);
    SelectObject(dc, old);
    DeleteObject(font);
    return 0;
}

int wmain(int argc, wchar_t **argv) {
    int height = argc > 1 ? _wtoi(argv[1]) : 14;
    if (height < 10 || height > 28) return 1;
    SetProcessDPIAware();
    HDC dc = CreateCompatibleDC(NULL);
    printf("DPI %d\n", GetDeviceCaps(dc, LOGPIXELSX));
    BITMAPINFO info = {0};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = WIDTH;
    info.bmiHeader.biHeight = -HEIGHT;
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    void *pixels;
    HBITMAP bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &pixels, NULL, 0);
    if (!bitmap) return 2;
    HGDIOBJ previous = SelectObject(dc, bitmap);
    PatBlt(dc, 0, 0, WIDTH, HEIGHT, WHITENESS);
    SetTextColor(dc, RGB(0, 0, 0));
    SetBkMode(dc, TRANSPARENT);
    for (unsigned int i = 0; i < ARRAYSIZE(names); ++i) {
        int result = text(dc, names[i], i, height);
        if (result) return result;
    }
    GdiFlush();
    HANDLE output = CreateFileW(L"letters.bgrx", GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    DWORD size;
    if (output == INVALID_HANDLE_VALUE ||
        !WriteFile(output, pixels, WIDTH * HEIGHT * 4, &size, NULL) || size != WIDTH * HEIGHT * 4) return 3;
    CloseHandle(output);
    SelectObject(dc, previous);
    DeleteObject(bitmap);
    DeleteDC(dc);
    return 0;
}
