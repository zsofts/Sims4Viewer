!macro preInit
  SetRegView 64
  WriteRegExpandStr HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation "$PROGRAMFILES64\ZS SIMS4 Viewer"
  WriteRegExpandStr HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation "$PROGRAMFILES64\ZS SIMS4 Viewer"
  SetRegView 32
  WriteRegExpandStr HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation "$PROGRAMFILES\ZS SIMS4 Viewer"
  WriteRegExpandStr HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation "$PROGRAMFILES\ZS SIMS4 Viewer"
!macroend

!macro customInit
  StrCpy $INSTDIR "$PROGRAMFILES64\ZS SIMS4 Viewer"
!macroend
