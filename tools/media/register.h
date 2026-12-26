/* Each transform owns a private COM class. Never take over a class pointing
 * at another server, or remove a newer registration during an old uninstall. */
static HMODULE module;

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) module = h;
    return TRUE;
}

/* Only an earlier content-addressed copy of this same DLL may be upgraded. */
static BOOL prior_version(const WCHAR *path, const WCHAR *previous)
{
    static const WCHAR root[] = L"C:\\WinHarbor Media\\";
    size_t prefix = ARRAYSIZE(root) - 1;
    if (wcsncmp(path, root, prefix) || wcsncmp(previous, root, prefix)) return FALSE;
    if (wcscspn(path + prefix, L"\\") != 64 ||
        wcsspn(previous + prefix, L"0123456789abcdef") != 64) return FALSE;
    return wcscmp(path + prefix + 64, previous + prefix + 64) == 0;
}

static HRESULT registration(BOOL install)
{
    WCHAR key[64] = L"CLSID\\", path[MAX_PATH], previous[MAX_PATH];
    if (!StringFromGUID2(encoder_id, key + 6, ARRAYSIZE(key) - 6)) return E_FAIL;
    wcscat(key, L"\\InprocServer32");
    DWORD size = GetModuleFileNameW(module, path, ARRAYSIZE(path));
    if (!size || size >= ARRAYSIZE(path)) return E_FAIL;
    HKEY server;
    DWORD len = sizeof(previous);
    LONG err = RegGetValueW(HKEY_CLASSES_ROOT, key, NULL, RRF_RT_REG_SZ, NULL, previous, &len);
    if (err == ERROR_SUCCESS) {
        if (lstrcmpiW(path, previous) && (!install || !prior_version(path, previous)))
            return HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS);
    } else if (err != ERROR_FILE_NOT_FOUND) {
        return HRESULT_FROM_WIN32(err);
    } else if (!install) {
        return S_FALSE;
    }

    if (!install) {
        HRESULT hr = MFTUnregister(*encoder_id);
        if (FAILED(hr)) return hr;
        return HRESULT_FROM_WIN32(RegDeleteKeyW(HKEY_CLASSES_ROOT, key));
    }

    err = RegCreateKeyExW(HKEY_CLASSES_ROOT, key, 0, NULL, 0, KEY_WRITE, NULL, &server, NULL);
    if (err) return HRESULT_FROM_WIN32(err);
    err = RegSetValueExW(server, NULL, 0, REG_SZ, (BYTE *)path, (size + 1) * sizeof(WCHAR));
    if (!err) err = RegSetValueExW(server, L"ThreadingModel", 0, REG_SZ, (BYTE *)L"Both", sizeof(L"Both"));
    RegCloseKey(server);
    if (err) return HRESULT_FROM_WIN32(err);
    MFT_REGISTER_TYPE_INFO in = {*major, *input_format}, out = {*major, *output_format};
    return MFTRegister(*encoder_id, *category, name, MFT_ENUM_FLAG_SYNCMFT, 1, &in, 1, &out, NULL);
}

__declspec(dllexport) HRESULT WINAPI DllRegisterServer(void)
{
    return registration(TRUE);
}

__declspec(dllexport) HRESULT WINAPI DllUnregisterServer(void)
{
    return registration(FALSE);
}
