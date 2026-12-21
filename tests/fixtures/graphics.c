/* Build separately for each D3D version: a missing DLL must fail its own test. */
#define COBJMACROS
#define INITGUID
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#if D3D == 8
#include <d3d8.h>
#elif D3D == 9
#include <d3d9.h>
#elif D3D == 10
#include <d3d10.h>
#elif D3D == 11
#include <d3d11.h>
#elif D3D == 12
#include <d3d12.h>
#else
#error D3D must be 8, 9, 10, 11 or 12
#endif

#define CHECK(call) do { HRESULT hr_ = (call); if (FAILED(hr_)) { \
    fprintf(stderr, "FAIL %s: 0x%08lx\n", #call, (unsigned long)hr_); return 2; } } while (0)

#if D3D >= 10
static int present(IUnknown *device_or_queue, HWND window)
{
    IDXGIFactory *factory;
    IDXGISwapChain *chain;
    DXGI_SWAP_CHAIN_DESC desc = {0};
    desc.BufferDesc.Width = desc.BufferDesc.Height = 128;
    desc.BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.OutputWindow = window;
    desc.Windowed = TRUE;
    desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    CHECK(CreateDXGIFactory(&IID_IDXGIFactory, (void **)&factory));
    CHECK(IDXGIFactory_CreateSwapChain(factory, device_or_queue, &desc, &chain));
    CHECK(IDXGISwapChain_Present(chain, 0, 0));
    IDXGISwapChain_Release(chain);
    IDXGIFactory_Release(factory);
    return 0;
}
#endif

static int exercise(HWND window)
{
#if D3D == 8
    /* MinGW supplies no 64-bit import library for D3D8. Resolve the same
       factory dynamically for both architectures, as a game would. */
    IDirect3D8 *(WINAPI *create)(UINT);
    FARPROC symbol = GetProcAddress(GetModuleHandleW(L"d3d8.dll"), "Direct3DCreate8");
    if (!symbol) return 1;
    memcpy(&create, &symbol, sizeof(create));
    IDirect3D8 *api = create(D3D_SDK_VERSION);
    if (!api) return 1;
    D3DDISPLAYMODE mode;
    CHECK(IDirect3D8_GetAdapterDisplayMode(api, D3DADAPTER_DEFAULT, &mode));
    D3DPRESENT_PARAMETERS params = {0};
    params.Windowed = TRUE;
    params.hDeviceWindow = window;
    params.SwapEffect = D3DSWAPEFFECT_DISCARD;
    params.BackBufferWidth = params.BackBufferHeight = 64;
    params.BackBufferFormat = mode.Format;
    params.Flags = D3DPRESENTFLAG_LOCKABLE_BACKBUFFER;
    IDirect3DDevice8 *dev;
    CHECK(IDirect3D8_CreateDevice(api, 0, D3DDEVTYPE_HAL, window, D3DCREATE_HARDWARE_VERTEXPROCESSING,
                                   &params, &dev));
    CHECK(IDirect3DDevice8_Clear(dev, 0, NULL, D3DCLEAR_TARGET, 0xff0033cc, 1.0f, 0));
    IDirect3DSurface8 *buffer;
    CHECK(IDirect3DDevice8_GetBackBuffer(dev, 0, D3DBACKBUFFER_TYPE_MONO, &buffer));
    D3DLOCKED_RECT data;
    CHECK(IDirect3DSurface8_LockRect(buffer, &data, NULL, D3DLOCK_READONLY));
    DWORD pixel = *(DWORD *)data.pBits & 0x00ffffff;
    CHECK(IDirect3DSurface8_UnlockRect(buffer));
    CHECK(IDirect3DDevice8_Present(dev, NULL, NULL, NULL, NULL));
    IDirect3DSurface8_Release(buffer);
    IDirect3DDevice8_Release(dev);
    IDirect3D8_Release(api);
    printf("readback %06lx\n", pixel);
    if (pixel != 0x0033cc) return 3;
#elif D3D == 9
    IDirect3D9 *api = Direct3DCreate9(D3D_SDK_VERSION);
    if (!api) return 1;
    D3DPRESENT_PARAMETERS params = {0};
    params.Windowed = TRUE;
    params.hDeviceWindow = window;
    params.SwapEffect = D3DSWAPEFFECT_DISCARD;
    params.BackBufferWidth = params.BackBufferHeight = 64;
    IDirect3DDevice9 *dev;
    CHECK(IDirect3D9_CreateDevice(api, 0, D3DDEVTYPE_HAL, window, D3DCREATE_HARDWARE_VERTEXPROCESSING,
                                  &params, &dev));
    IDirect3DSurface9 *src, *dest;
    CHECK(IDirect3DDevice9_CreateRenderTarget(dev, 8, 8, D3DFMT_A8R8G8B8, D3DMULTISAMPLE_NONE,
                                            0, FALSE, &src, NULL));
    CHECK(IDirect3DDevice9_CreateOffscreenPlainSurface(dev, 8, 8, D3DFMT_A8R8G8B8,
                                                      D3DPOOL_SYSTEMMEM, &dest, NULL));
    CHECK(IDirect3DDevice9_ColorFill(dev, src, NULL, 0xff226622));
    CHECK(IDirect3DDevice9_GetRenderTargetData(dev, src, dest));
    D3DLOCKED_RECT data;
    CHECK(IDirect3DSurface9_LockRect(dest, &data, NULL, D3DLOCK_READONLY));
    DWORD pixel = *(DWORD *)data.pBits;
    CHECK(IDirect3DSurface9_UnlockRect(dest));
    CHECK(IDirect3DDevice9_Clear(dev, 0, NULL, D3DCLEAR_TARGET, pixel, 1.0f, 0));
    CHECK(IDirect3DDevice9_Present(dev, NULL, NULL, NULL, NULL));
    IDirect3DSurface9_Release(dest);
    IDirect3DSurface9_Release(src);
    IDirect3DDevice9_Release(dev);
    IDirect3D9_Release(api);
    printf("readback %08lx\n", pixel);
    if (pixel != 0xff226622) return 3;
#elif D3D == 10
    ID3D10Device *dev;
    CHECK(D3D10CreateDevice(NULL, D3D10_DRIVER_TYPE_HARDWARE, NULL, 0, D3D10_SDK_VERSION, &dev));
    /* Wine's d3d10.dll is the entry point. DXVK supplies d3d10core.dll. */
    char core_path[1024];
    HMODULE core = GetModuleHandleW(L"d3d10core.dll");
    if (!core || !GetModuleFileNameA(core, core_path, sizeof(core_path))) return 6;
    printf("D3D10Core loaded from %s\n", core_path);
    D3D10_TEXTURE2D_DESC desc = {0};
    desc.Width = desc.Height = 8;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BindFlags = D3D10_BIND_RENDER_TARGET;
    ID3D10Texture2D *source, *dest;
    CHECK(ID3D10Device_CreateTexture2D(dev, &desc, NULL, &source));
    desc.BindFlags = 0;
    desc.Usage = D3D10_USAGE_STAGING;
    desc.CPUAccessFlags = D3D10_CPU_ACCESS_READ;
    CHECK(ID3D10Device_CreateTexture2D(dev, &desc, NULL, &dest));
    ID3D10RenderTargetView *view;
    CHECK(ID3D10Device_CreateRenderTargetView(dev, (ID3D10Resource *)source, NULL, &view));
    const float color[] = {1.f, 0.f, 0.f, 1.f};
    ID3D10Device_ClearRenderTargetView(dev, view, color);
    ID3D10Device_CopyResource(dev, (ID3D10Resource *)dest, (ID3D10Resource *)source);
    D3D10_MAPPED_TEXTURE2D data;
    CHECK(ID3D10Texture2D_Map(dest, 0, D3D10_MAP_READ, 0, &data));
    DWORD pixel = *(DWORD *)data.pData;
    ID3D10Texture2D_Unmap(dest, 0);
    if (present((IUnknown *)dev, window)) return 5;
    ID3D10RenderTargetView_Release(view);
    ID3D10Texture2D_Release(source);
    ID3D10Texture2D_Release(dest);
    ID3D10Device_Release(dev);
    printf("readback %08lx\n", pixel);
    if (pixel != 0xff0000ff) return 3;
#elif D3D == 11
    ID3D11Device *dev;
    ID3D11DeviceContext *ctx;
    D3D_FEATURE_LEVEL level;
    CHECK(D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0, NULL, 0, D3D11_SDK_VERSION,
                            &dev, &level, &ctx));
    D3D11_TEXTURE2D_DESC desc = {0};
    desc.Width = desc.Height = 8;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BindFlags = D3D11_BIND_RENDER_TARGET;
    ID3D11Texture2D *source, *dest;
    CHECK(ID3D11Device_CreateTexture2D(dev, &desc, NULL, &source));
    desc.BindFlags = 0;
    desc.Usage = D3D11_USAGE_STAGING;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    CHECK(ID3D11Device_CreateTexture2D(dev, &desc, NULL, &dest));
    ID3D11RenderTargetView *view;
    CHECK(ID3D11Device_CreateRenderTargetView(dev, (ID3D11Resource *)source, NULL, &view));
    const float color[] = {0.f, 1.f, 0.f, 1.f};
    ID3D11DeviceContext_ClearRenderTargetView(ctx, view, color);
    ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)dest, (ID3D11Resource *)source);
    D3D11_MAPPED_SUBRESOURCE data;
    CHECK(ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)dest, 0, D3D11_MAP_READ, 0, &data));
    DWORD pixel = *(DWORD *)data.pData;
    ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)dest, 0);
    if (present((IUnknown *)dev, window)) return 5;
    ID3D11RenderTargetView_Release(view);
    ID3D11Texture2D_Release(source);
    ID3D11Texture2D_Release(dest);
    ID3D11DeviceContext_Release(ctx);
    ID3D11Device_Release(dev);
    printf("feature %x readback %08lx\n", (unsigned)level, pixel);
    if (pixel != 0xff00ff00) return 3;
#else
    ID3D12Device *dev;
    ID3D12CommandQueue *queue;
    ID3D12Fence *fence;
    D3D12_COMMAND_QUEUE_DESC desc = {0};
    CHECK(D3D12CreateDevice(NULL, D3D_FEATURE_LEVEL_11_0, &IID_ID3D12Device, (void **)&dev));
    CHECK(ID3D12Device_CreateCommandQueue(dev, &desc, &IID_ID3D12CommandQueue, (void **)&queue));
    CHECK(ID3D12Device_CreateFence(dev, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&fence));
    HANDLE ready = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!ready) return 1;
    CHECK(ID3D12Fence_SetEventOnCompletion(fence, 1234, ready));
    CHECK(ID3D12CommandQueue_Signal(queue, fence, 1234));
    if (WaitForSingleObject(ready, 15000) != WAIT_OBJECT_0 || ID3D12Fence_GetCompletedValue(fence) != 1234)
        return 3;
    puts("GPU fence 1234");
    if (present((IUnknown *)queue, window)) return 5;
    CloseHandle(ready);
    ID3D12Fence_Release(fence);
    ID3D12CommandQueue_Release(queue);
    ID3D12Device_Release(dev);
#endif
    return 0;
}

/* Portable games commonly save beside their executable using a rename.
   The current working directory can differ from the module directory. */
static int update_save(void)
{
    wchar_t temp[1024], save[1024];
    DWORD length = GetModuleFileNameW(NULL, temp, 1024);
    if (!length || length >= 1000) return 10;
    wchar_t *name = wcsrchr(temp, L'\\');
    if (!name) return 11;
    wcscpy(name + 1, L"slot.sav");
    wcscpy(save, temp);
    wcscpy(name + 1, L"slot.tmp");
    HANDLE file = CreateFileW(save, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (file == INVALID_HANDLE_VALUE) return 12;
    char level;
    DWORD count;
    BOOL ok = ReadFile(file, &level, 1, &count, NULL);
    CloseHandle(file);
    if (!ok || count != 1) return 13;
    ++level;
    file = CreateFileW(temp, GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
    if (file == INVALID_HANDLE_VALUE) return 14;
    ok = WriteFile(file, &level, 1, &count, NULL);
    CloseHandle(file);
    if (!ok || count != 1) return 15;
    return MoveFileExW(temp, save, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) ? 0 : 16;
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "save")) return update_save();
    char path[1024], name[32];
    snprintf(name, sizeof(name), "d3d%d.dll", D3D);
    HMODULE module = D3D == 8 ? LoadLibraryA(name) : GetModuleHandleA(name);
    if (!module || !GetModuleFileNameA(module, path, sizeof(path))) return 4;
    printf("D3D%d %zu-bit loaded from %s\n", D3D, sizeof(void *) * 8, path);
    HWND window = CreateWindowW(L"STATIC", L"WinHarbor graphics test", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                                0, 0, 192, 192, NULL, NULL, NULL, NULL);
    if (!window) return 2;
    int result = exercise(window);
    DestroyWindow(window);
    if (!result) printf("PASS D3D%d Present\n", D3D);
    return result;
}
