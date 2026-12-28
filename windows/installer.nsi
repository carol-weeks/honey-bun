; SPDX-License-Identifier: AGPL-3.0-or-later
; Family Sharing for Windows: installs for this user only (no administrator rights needed).
Unicode true
!include "MUI2.nsh"
Name "Family Sharing"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\Family Sharing"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define UKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\FamilySharing"
!define MUI_ICON "${SRC}/icon.ico"
!insertmacro MUI_PAGE_LICENSE "${SRC}/LICENSE.txt"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\FamilySharing.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!macro AskToStop
  ; Asks a running Family Sharing, and its server, to stop by themselves.
  IfFileExists "$LOCALAPPDATA\Family Sharing Data\*.*" 0 +4
  FileOpen $0 "$LOCALAPPDATA\Family Sharing Data\quit-please" w
  FileClose $0
  Sleep 1500
  IfFileExists "$LOCALAPPDATA\Family Sharing Data\server\*.*" 0 +4
  FileOpen $0 "$LOCALAPPDATA\Family Sharing Data\server\stop-please" w
  FileClose $0
  Sleep 2500
!macroend
Section
  !insertmacro AskToStop
  SetOutPath "$INSTDIR"
  File /r "${SRC}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Family Sharing.lnk" "$INSTDIR\FamilySharing.exe" "" "$INSTDIR\icon.ico"
  CreateShortcut "$DESKTOP\Family Sharing.lnk" "$INSTDIR\FamilySharing.exe" "" "$INSTDIR\icon.ico"
  WriteRegStr HKCU "${UKEY}" "DisplayName" "Family Sharing"
  WriteRegStr HKCU "${UKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
  !insertmacro AskToStop
  Delete "$SMPROGRAMS\Family Sharing.lnk"
  Delete "$DESKTOP\Family Sharing.lnk"
  RMDir /r "$LOCALAPPDATA\Programs\Family Sharing"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Family Sharing"
  DeleteRegKey HKCU "${UKEY}"
SectionEnd
