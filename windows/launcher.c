/* Family Sharing for Windows: starts the app with the Python that ships with it.
   Copyright (C) 2026 Carol and Josh (jhdrummer3).
   SPDX-License-Identifier: AGPL-3.0-or-later */
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show) {
    wchar_t dir[MAX_PATH], line[4 * MAX_PATH];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    wchar_t *slash;
    (void) inst; (void) prev; (void) show;
    if (!GetModuleFileNameW(NULL, dir, MAX_PATH)) return 1;
    slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    _snwprintf(line, sizeof line / sizeof line[0] - 1,
               L"\"%ls\\python\\pythonw.exe\" \"%ls\\app\\family_sharing\\__main__.py\"%ls",
               dir, dir, wcsstr(args, L"--background") ? L" --background" : L"");
    line[sizeof line / sizeof line[0] - 1] = 0;
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    if (!CreateProcessW(NULL, line, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        MessageBoxW(NULL, L"Family Sharing could not start. Please install it again.",
                    L"Family Sharing", MB_ICONERROR);
        return 1;
    }
    AllowSetForegroundWindow(pi.dwProcessId);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return 0;
}
