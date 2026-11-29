import AppKit
import PlovCore
import SwiftUI

/// Native SwiftUI Settings window for Bib, modeled on Handy's compact sidebar-and-grouped-rows
/// clarity and styled in Bib's dark frosted glass design.
struct BibSettingsView: View {
    @Bindable var store: BibSettingsStore
    let appState: PlovAppState
    @Binding var selectedTab: BibSettingsTab
    let onOpenFullHUD: @MainActor () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    @State private var apiKeyDraft: String = ""
    @State private var historyFilter: HistoryFilter = .all
    @State private var showingClearMemoryConfirm: Bool = false
    @State private var showingResetConfirm: Bool = false

    private enum HistoryFilter: String, CaseIterable {
        case all = "All"
        case local = "Local"
        case online = "Online"
    }

    var body: some View {
        ZStack {
            BibGlassBackground(reduceTransparency: reduceTransparency)
                .ignoresSafeArea(.all)

            HStack(spacing: 0) {
                sidebar
                    .frame(width: 204)

                Rectangle()
                    .fill(.white.opacity(0.09))
                    .frame(width: 0.75)
                    .ignoresSafeArea(.all, edges: .top)

                detailPane
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .ignoresSafeArea(.all, edges: .top)
        .preferredColorScheme(.dark)
        .onChange(of: selectedTab) { _, nextTab in
            if nextTab == .models {
                Task { await store.refreshModelsStatus() }
            } else if nextTab == .history {
                Task { await store.refreshHistory() }
            } else if nextTab == .voice {
                store.audioDevices.refresh()
            }
        }
        .task {
            await store.refreshModelsStatus()
            await store.refreshHistory()
        }
    }

    // MARK: - Left Sidebar (Handy Layout: Header + Nav + Bottom Model Indicator & Version)

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Top Brand Header (clears macOS traffic lights comfortably)
            HStack(spacing: 10) {
                PlovGhostBuddyView(
                    size: 28,
                    posture: store.handoffStatus == .offlineFallback ? .idle : .happy,
                    tracksGlobalCursor: false,
                    animateContinuously: false
                )
                VStack(alignment: .leading, spacing: 1) {
                    Text("BIP")
                        .font(.system(size: 15, weight: .bold, design: .rounded))
                        .foregroundStyle(.white.opacity(0.95))
                    Text("Settings")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(.white.opacity(0.45))
                }
                Spacer(minLength: 0)
            }
            .padding(.top, 44)
            .padding(.horizontal, 16)
            .padding(.bottom, 16)

            // Navigation items
            ScrollView(.vertical, showsIndicators: false) {
                VStack(spacing: 3) {
                    ForEach(BibSettingsTab.allCases) { tab in
                        sidebarButton(for: tab)
                    }
                }
                .padding(.horizontal, 10)
            }

            Spacer(minLength: 8)

            // Bottom Model & Offline/Online Handoff Indicator (Handy signature)
            VStack(alignment: .leading, spacing: 8) {
                Button {
                    withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                        selectedTab = .models
                    }
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 6) {
                            Circle()
                                .fill(sidebarStatusDotColor)
                                .frame(width: 7, height: 7)
                            Text(store.sidebarModelLabel)
                                .font(.system(size: 11.5, weight: .semibold))
                                .foregroundStyle(.white.opacity(0.92))
                                .lineLimit(1)
                            Spacer(minLength: 4)
                            Image(systemName: store.networkMonitor.isOnline ? "wifi" : "wifi.slash")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(store.networkMonitor.isOnline ? .white.opacity(0.55) : Color(red: 1.0, green: 0.66, blue: 0.18))
                        }

                        Text(store.handoffStatus.badgeTitle)
                            .font(.system(size: 10.5, weight: .medium))
                            .foregroundStyle(.white.opacity(0.50))
                            .lineLimit(1)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 8)
                    .background(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .fill(.white.opacity(0.065))
                            .overlay(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .strokeBorder(.white.opacity(0.10), lineWidth: 0.7)
                            )
                    )
                }
                .buttonStyle(.plain)
                .help("Active model & offline/online status — click to open Models")

                HStack {
                    Text("BIP v0.3.0")
                        .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.36))
                    Spacer(minLength: 0)
                    Text(appState.connectionState == .connected ? "Engine Live" : "Local Shell")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(appState.connectionState == .connected ? Color(red: 0.30, green: 0.84, blue: 0.50).opacity(0.85) : .white.opacity(0.36))
                }
                .padding(.horizontal, 4)
            }
            .padding(.horizontal, 10)
            .padding(.bottom, 12)
        }
        .background(Color.black.opacity(0.22).ignoresSafeArea(.all))
    }

    private func sidebarButton(for tab: BibSettingsTab) -> some View {
        let isSelected = selectedTab == tab
        return Button {
            withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                selectedTab = tab
            }
        } label: {
            HStack(spacing: 9) {
                Image(systemName: tab.symbolName)
                    .font(.system(size: 13, weight: isSelected ? .semibold : .medium))
                    .foregroundStyle(isSelected ? .white : .white.opacity(0.58))
                    .frame(width: 18)

                Text(tab.title)
                    .font(.system(size: 13, weight: isSelected ? .semibold : .medium))
                    .foregroundStyle(isSelected ? .white : .white.opacity(0.74))
                    .lineLimit(1)

                Spacer(minLength: 0)

                if tab == .models && store.handoffStatus == .offlineFallback {
                    Circle()
                        .fill(Color(red: 1.0, green: 0.66, blue: 0.18))
                        .frame(width: 6, height: 6)
                } else if tab == .models && (store.handoffStatus == .cloudOnline || store.handoffStatus == .resumedOnline) {
                    Circle()
                        .fill(Color(red: 0.36, green: 0.78, blue: 1.0))
                        .frame(width: 6, height: 6)
                }
            }
            .padding(.horizontal, 10)
            .frame(height: 32)
            .background(
                RoundedRectangle(cornerRadius: 8.5, style: .continuous)
                    .fill(isSelected ? .white.opacity(0.14) : .clear)
                    .overlay(
                        RoundedRectangle(cornerRadius: 8.5, style: .continuous)
                            .strokeBorder(.white.opacity(isSelected ? 0.14 : 0), lineWidth: 0.7)
                    )
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private var sidebarStatusDotColor: Color {
        switch store.handoffStatus {
        case .disabled: Color(red: 0.28, green: 0.84, blue: 0.50)
        case .unconfigured: Color.white.opacity(0.45)
        case .cloudReady, .cloudOnline, .resumedOnline: Color(red: 0.35, green: 0.78, blue: 1.0)
        case .offlineFallback: Color(red: 1.0, green: 0.66, blue: 0.18)
        }
    }

    // MARK: - Right Content Pane

    private var detailPane: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 10) {
                Image(systemName: selectedTab.symbolName)
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.86))
                Text(selectedTab.title)
                    .font(.system(size: 18, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.96))
                Spacer(minLength: 0)
            }
            .padding(.top, 26)
            .padding(.horizontal, 22)
            .padding(.bottom, 14)

            ScrollView(.vertical, showsIndicators: true) {
                VStack(alignment: .leading, spacing: 18) {
                    switch selectedTab {
                    case .general: generalTab
                    case .voice: voiceTab
                    case .models: modelsTab
                    case .personality: personalityTab
                    case .safety: safetyTab
                    case .privacyPartners: privacyPartnersTab
                    case .history: historyTab
                    case .info: infoTab
                    }
                }
                .padding(.horizontal, 22)
                .padding(.bottom, 26)
            }
        }
    }

    // MARK: - 1. General Tab

    private var generalTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            brainPickerCard(alwaysShowGeminiSetup: false)

            BibSettingsSectionCard(
                title: "Shortcuts",
                subtitle: "Click any shortcut to record a new key combination",
                trailingHeader: AnyView(
                    Button("Reset Defaults") {
                        store.resetHotkeysToDefaults()
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(.white.opacity(0.56))
                )
            ) {
                BibSettingsRow(
                    title: "Push-to-Talk",
                    subtitle: "Hold to speak to BIP locally",
                    symbolName: "mic.fill",
                    symbolTint: Color(red: 0.40, green: 0.78, blue: 1.0)
                ) {
                    BibShortcutRecorderView(combo: $store.settings.pushToTalkHotkey, allowBareEscape: false)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Command HUD",
                    subtitle: "Open BIP's glass ask bar anywhere",
                    symbolName: "sparkles",
                    symbolTint: Color(red: 0.72, green: 0.64, blue: 1.0)
                ) {
                    BibShortcutRecorderView(combo: $store.settings.commandHUDHotkey, allowBareEscape: false)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Dictation",
                    subtitle: "Insert local on-device speech into focused field",
                    symbolName: "text.cursor",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54)
                ) {
                    BibShortcutRecorderView(combo: $store.settings.dictationHotkey, allowBareEscape: false)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Cancel / Clear Overlay",
                    subtitle: "Stop active speech, lasso, or screen drawings",
                    symbolName: "xmark.circle",
                    symbolTint: Color(red: 1.0, green: 0.56, blue: 0.42)
                ) {
                    BibShortcutRecorderView(combo: $store.settings.cancelHotkey, allowBareEscape: true)
                }
            }

            BibSettingsSectionCard(title: "Behavior") {
                BibSettingsRow(
                    title: "Trigger Behavior",
                    subtitle: store.settings.hotkeyBehavior.subtitle,
                    symbolName: "hand.tap",
                    symbolTint: Color(red: 0.42, green: 0.76, blue: 1.0)
                ) {
                    Picker("", selection: $store.settings.hotkeyBehavior) {
                        ForEach(BibHotkeyBehavior.allCases, id: \.self) { mode in
                            Text(mode.title).tag(mode)
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.segmented)
                    .frame(width: 196)
                }

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Screen-Edge Glow",
                    subtitle: "Soft multicolor light blooms from BIP while listening and flows while thinking",
                    symbolName: "sparkles.rectangle.stack.fill",
                    symbolTint: Color(red: 0.56, green: 0.78, blue: 1.0),
                    isOn: $store.settings.screenEdgeGlowEnabled
                )

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Launch at Login",
                    subtitle: store.launchAtLoginNotice ?? "Start BIP automatically in the menu bar when you sign in",
                    symbolName: "power",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54),
                    isOn: Binding(
                        get: { store.settings.launchAtLogin },
                        set: { store.setLaunchAtLogin($0) }
                    )
                )
            }

            BibSettingsSectionCard(
                title: "Where BIP Lives",
                subtitle: "Choose how BIP anchors on your Mac desktop"
            ) {
                HStack(spacing: 10) {
                    ForEach(BibPlacement.allCases, id: \.self) { placement in
                        placementCard(placement)
                    }
                }
                .padding(12)
            }
        }
    }

    private func placementCard(_ placement: BibPlacement) -> some View {
        let isSelected = store.settings.placement == placement
        return Button {
            withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                store.settings.placement = placement
            }
        } label: {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Image(systemName: placement.symbolName)
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(isSelected ? .white : .white.opacity(0.62))
                    Spacer(minLength: 0)
                    Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 13))
                        .foregroundStyle(isSelected ? Color(red: 0.42, green: 0.78, blue: 1.0) : .white.opacity(0.24))
                }
                Text(placement.title)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.94))
                Text(placement.subtitle)
                    .font(.system(size: 10.5))
                    .foregroundStyle(.white.opacity(0.48))
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(11)
            .frame(maxWidth: .infinity, minHeight: 82, alignment: .topLeading)
            .background(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(isSelected ? Color(red: 0.28, green: 0.62, blue: 1.0).opacity(0.18) : .white.opacity(0.04))
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .strokeBorder(
                                isSelected ? Color(red: 0.45, green: 0.78, blue: 1.0).opacity(0.75) : .white.opacity(0.10),
                                lineWidth: isSelected ? 1.1 : 0.8
                            )
                    )
            )
        }
        .buttonStyle(.plain)
    }

    // MARK: - 2. Voice Tab

    private var voiceTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            BibSettingsSectionCard(
                title: "Language",
                subtitle: "Voice recognition and replies stay 100% local on Apple Silicon"
            ) {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(spacing: 12) {
                        Image(systemName: "globe")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(Color(red: 0.42, green: 0.78, blue: 1.0))
                            .frame(width: 24, height: 24)
                            .background(
                                RoundedRectangle(cornerRadius: 6.5, style: .continuous)
                                    .fill(Color(red: 0.42, green: 0.78, blue: 1.0).opacity(0.14))
                            )
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Spoken Language")
                                .font(.system(size: 13, weight: .medium))
                                .foregroundStyle(.white.opacity(0.94))
                            Text("Used for on-device Speech / Whisper STT and BIP replies")
                                .font(.system(size: 11.5))
                                .foregroundStyle(.white.opacity(0.48))
                        }
                        Spacer(minLength: 0)
                    }
                    BibLanguageChipsView(selected: $store.settings.language)
                        .padding(.leading, 36)
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 12)
            }

            BibSettingsSectionCard(
                title: "Audio Devices",
                trailingHeader: AnyView(
                    Button {
                        store.audioDevices.refresh()
                    } label: {
                        Label("Refresh", systemImage: "arrow.clockwise")
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(.white.opacity(0.58))
                    }
                    .buttonStyle(.plain)
                )
            ) {
                BibSettingsRow(
                    title: "Microphone",
                    subtitle: "Input used for Push-to-Talk and Dictation",
                    symbolName: "mic",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54)
                ) {
                    Picker("", selection: $store.settings.micDeviceUID) {
                        Text("System Default").tag("system_default")
                        ForEach(store.audioDevices.inputDevices) { device in
                            Text(device.isDefault ? "\(device.name) (Default)" : device.name)
                                .tag(device.uid)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 210)
                }

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Speak Replies",
                    subtitle: "Read BIP's replies aloud via local Phonon (or Gradium online)",
                    symbolName: "speaker.wave.2.fill",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54),
                    isOn: $store.settings.speakReplies
                )

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Output Device",
                    subtitle: "Speaker or headphones for BIP's voice playback",
                    symbolName: "hifispeaker",
                    symbolTint: Color(red: 0.62, green: 0.74, blue: 1.0)
                ) {
                    Picker("", selection: $store.settings.outputDeviceUID) {
                        Text("System Default").tag("system_default")
                        ForEach(store.audioDevices.outputDevices) { device in
                            Text(device.isDefault ? "\(device.name) (Default)" : device.name)
                                .tag(device.uid)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 210)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Voice Volume",
                    subtitle: "Playback gain for local Phonon TTS",
                    symbolName: "speaker.wave.3",
                    symbolTint: Color(red: 0.74, green: 0.68, blue: 1.0)
                ) {
                    HStack(spacing: 8) {
                        Image(systemName: "speaker.fill")
                            .font(.system(size: 10))
                            .foregroundStyle(.white.opacity(0.45))
                        Slider(value: $store.settings.voiceVolume, in: 0...1, step: 0.05)
                            .frame(width: 132)
                            .tint(.white)
                        Text(verbatim: "\(Int((store.settings.voiceVolume * 100).rounded()))%")
                            .font(.system(size: 11.5, weight: .semibold, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.76))
                            .frame(width: 38, alignment: .trailing)
                    }
                }

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Mute During Recording",
                    subtitle: "Silence playback automatically while the microphone is listening",
                    symbolName: "speaker.slash",
                    symbolTint: Color(red: 1.0, green: 0.64, blue: 0.24),
                    isOn: $store.settings.muteDuringRecording
                )
            }

            dictationVoiceSection
        }
    }

    private var dictationVoiceSection: some View {
        let dictation = appState.dictationSettings
        let hook = appState.dictationSettingsHook
        return BibSettingsSectionCard(
            title: "Local Whisper Dictation",
            subtitle: "Offline speech-to-text directly into any focused app · zero LLM unless you say \"Hey BIP\""
        ) {
            BibSettingsToggleRow(
                title: "Enable Local Dictation",
                subtitle: "Hold \(dictation.hotkey.shortBadge) or \(store.settings.dictationHotkey.displayString) to dictate locally",
                symbolName: "waveform.and.mic",
                symbolTint: Color(red: 0.42, green: 0.78, blue: 1.0),
                isOn: Binding(
                    get: { appState.dictationSettings.isEnabled },
                    set: { enabled in hook?.updateSettings { $0.isEnabled = enabled } }
                )
            )

            if dictation.isEnabled {
                BibSettingsDivider()

                BibSettingsRow(
                    title: "Dictation Hotkey Preset",
                    subtitle: "Modifier-only keys keep working even during macOS Secure Input",
                    symbolName: "keyboard",
                    symbolTint: Color(red: 0.62, green: 0.74, blue: 1.0)
                ) {
                    Picker("", selection: Binding(
                        get: { appState.dictationSettings.hotkey },
                        set: { value in hook?.updateSettings { $0.hotkey = value } }
                    )) {
                        ForEach(DictationHotkey.allCases) { option in
                            Text(option.shortBadge).tag(option)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 170)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Trigger Mode",
                    subtitle: "Push-to-talk hold, toggle, or hold-or-tap hybrid",
                    symbolName: "hand.tap",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54)
                ) {
                    Picker("", selection: Binding(
                        get: { appState.dictationSettings.activationMode },
                        set: { value in hook?.updateSettings { $0.activationMode = value } }
                    )) {
                        ForEach(DictationActivationMode.allCases) { mode in
                            Text(mode.displayName).tag(mode)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 210)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Dictation Language",
                    subtitle: "Auto-detect or lock Whisper to DE, EN, or TR",
                    symbolName: "character.bubble",
                    symbolTint: Color(red: 0.42, green: 0.78, blue: 1.0)
                ) {
                    Picker("", selection: Binding(
                        get: { appState.dictationSettings.language },
                        set: { value in hook?.updateSettings { $0.language = value } }
                    )) {
                        ForEach(DictationLanguage.allCases) { lang in
                            Text(lang.displayName).tag(lang)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 170)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Insert Method",
                    subtitle: "Receipt-sequenced Cmd+V preserves your clipboard automatically",
                    symbolName: "doc.on.clipboard",
                    symbolTint: Color(red: 0.74, green: 0.68, blue: 1.0)
                ) {
                    Picker("", selection: Binding(
                        get: { appState.dictationSettings.pasteMethod },
                        set: { value in hook?.updateSettings { $0.pasteMethod = value } }
                    )) {
                        ForEach(DictationPasteMethod.allCases) { method in
                            Text(method.displayName).tag(method)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 230)
                }

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Restore Previous Clipboard",
                    subtitle: "Restores your original clipboard once the focused app reads the paste",
                    symbolName: "arrow.uturn.backward.circle",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54),
                    isOn: Binding(
                        get: { appState.dictationSettings.clipboardHandling == .restorePrevious },
                        set: { restore in
                            hook?.updateSettings {
                                $0.clipboardHandling = restore ? .restorePrevious : .keepTranscript
                            }
                        }
                    )
                )

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Voice Activity Detection (VAD)",
                    subtitle: "Trims leading/trailing silence and skips Whisper on noise-only clips",
                    symbolName: "waveform.path.ecg",
                    symbolTint: Color(red: 0.42, green: 0.78, blue: 1.0),
                    isOn: Binding(
                        get: { appState.dictationSettings.vadEnabled },
                        set: { enabled in hook?.updateSettings { $0.vadEnabled = enabled } }
                    )
                )

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Route \"Hey BIP, ...\" to BIP Agent",
                    subtitle: "Starts BIP only when you say the wake phrase; everything else pastes directly",
                    symbolName: "sparkles",
                    symbolTint: Color(red: 0.98, green: 0.78, blue: 0.32),
                    isOn: Binding(
                        get: { appState.dictationSettings.bibWakeWordRoutingEnabled },
                        set: { enabled in hook?.updateSettings { $0.bibWakeWordRoutingEnabled = enabled } }
                    )
                )
            }
        }
    }

    // MARK: - Top-Level Brain Picker (Offline / Gemini / Auto)

    private func brainPickerCard(alwaysShowGeminiSetup: Bool) -> some View {
        let activeBrain = store.settings.effectiveBrainMode
        let showsGeminiSetup = alwaysShowGeminiSetup || activeBrain != .offline

        return BibSettingsSectionCard(
            title: "Brain",
            subtitle: "Switch instantly between Offline local models, Gemini online, or Auto handoff",
            trailingHeader: AnyView(
                BibStatusPill(
                    text: brainCardStatusPillText,
                    tint: sidebarStatusDotColor
                )
            )
        ) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 10) {
                    ForEach(BibBrainMode.allCases) { mode in
                        brainOptionCard(mode)
                    }
                }
                .padding(.horizontal, 12)
                .padding(.top, 12)

                Text(activeBrain.detailDescription)
                    .font(.system(size: 11.5))
                    .foregroundStyle(.white.opacity(0.62))
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.bottom, showsGeminiSetup && !store.settings.offlineOnly ? 4 : 0)

                if store.settings.offlineOnly {
                    HStack(spacing: 8) {
                        Image(systemName: "airplane")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(Color(red: 1.0, green: 0.68, blue: 0.24))
                        Text("Offline-Only Mode is active in Privacy & Partners. Brain is locked to Offline.")
                            .font(.system(size: 11))
                            .foregroundStyle(.white.opacity(0.74))
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 4)
                        Button("Turn Off") {
                            store.settings.offlineOnly = false
                        }
                        .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(
                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .fill(Color(red: 1.0, green: 0.66, blue: 0.18).opacity(0.12))
                            .overlay(
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .strokeBorder(Color(red: 1.0, green: 0.66, blue: 0.18).opacity(0.32), lineWidth: 0.7)
                            )
                    )
                    .padding(.horizontal, 12)
                }

                if !showsGeminiSetup {
                    HStack(spacing: 5) {
                        Image(systemName: "checkmark.shield.fill")
                            .font(.system(size: 10))
                            .foregroundStyle(Color(red: 0.34, green: 0.84, blue: 0.54))
                        Text("Safety approvals and 2FA freeze stay local and always apply.")
                            .font(.system(size: 11))
                            .foregroundStyle(.white.opacity(0.48))
                    }
                    .padding(.horizontal, 14)
                    .padding(.bottom, 12)
                }
            }

            if showsGeminiSetup {
                BibSettingsDivider()

                BibSettingsRow(
                    title: "Gemini Model",
                    subtitle: "Flash is fast; Neon takes hard cases",
                    symbolName: "sparkles",
                    symbolTint: Color(red: 0.36, green: 0.78, blue: 1.0)
                ) {
                    Picker("", selection: Binding(
                        get: {
                            let valid = BibCloudProvider.gemini.availableModels.contains { $0.id == store.settings.cloudModel }
                            return valid ? store.settings.cloudModel : BibCloudProvider.gemini.defaultModel
                        },
                        set: { newModel in
                            store.settings.cloudProvider = .gemini
                            store.settings.cloudModel = newModel
                        }
                    )) {
                        ForEach(BibCloudProvider.gemini.availableModels, id: \.id) { item in
                            Text(item.label).tag(item.id)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 196)
                }

                BibSettingsDivider()

                // Gemini API key stored strictly in macOS Keychain + Test connection button
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 12) {
                        // Same tinted tile as every other settings row.
                        Image(systemName: "key.fill")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Color(red: 0.98, green: 0.78, blue: 0.32))
                            .frame(width: 24, height: 24)
                            .background(
                                RoundedRectangle(cornerRadius: 6.5, style: .continuous)
                                    .fill(Color(red: 0.98, green: 0.78, blue: 0.32).opacity(0.14))
                            )
                        Text("Gemini API Key")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(.white.opacity(0.94))
                        Spacer(minLength: 0)
                        BibStatusPill(
                            text: store.hasGeminiKey ? "In macOS Keychain" : "Not Set",
                            tint: store.hasGeminiKey
                                ? Color(red: 0.30, green: 0.84, blue: 0.52)
                                : Color.white.opacity(0.50)
                        )
                    }

                    HStack(spacing: 8) {
                        SecureField(
                            store.hasGeminiKey
                                ? "Key saved in Keychain (paste new key to replace)"
                                : "AQ...",
                            text: $apiKeyDraft
                        )
                        .textFieldStyle(.plain)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 10)
                        .frame(height: 28)
                        .background(
                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                .fill(.black.opacity(0.28))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                                        .strokeBorder(.white.opacity(0.14), lineWidth: 0.8)
                                )
                        )

                        Button("Save") {
                            store.saveAPIKey(apiKeyDraft, for: .gemini)
                            apiKeyDraft = ""
                        }
                        .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: true))
                        .disabled(apiKeyDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

                        if store.hasGeminiKey {
                            Button("Remove") {
                                store.deleteAPIKey(for: .gemini)
                                apiKeyDraft = ""
                            }
                            .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
                        }

                        Button {
                            store.testCloudConnection(provider: .gemini)
                        } label: {
                            if store.isTestingCloud {
                                ProgressView().controlSize(.mini)
                            } else {
                                Text("Test connection")
                            }
                        }
                        .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
                        .disabled(store.isTestingCloud || !store.hasGeminiKey)
                    }

                    HStack(spacing: 5) {
                        Image(systemName: "lock.shield.fill")
                            .font(.system(size: 10))
                            .foregroundStyle(.white.opacity(0.42))
                        Text("Stored exclusively in macOS Keychain (never in files or logs). Falls back to Offline automatically without network. Safety approvals & 2FA freeze always stay local.")
                            .font(.system(size: 11))
                            .foregroundStyle(.white.opacity(0.48))
                            .fixedSize(horizontal: false, vertical: true)
                    }

                    if let msg = store.cloudTestMessage {
                        HStack(spacing: 6) {
                            Image(systemName: store.cloudTestSucceeded == true ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                                .font(.system(size: 11, weight: .semibold))
                            Text(msg)
                                .font(.system(size: 11.5, weight: .medium))
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .foregroundStyle(
                            store.cloudTestSucceeded == true
                                ? Color(red: 0.34, green: 0.86, blue: 0.56)
                                : (store.cloudTestSucceeded == false
                                    ? Color(red: 1.0, green: 0.68, blue: 0.24)
                                    : .white.opacity(0.65))
                        )
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 11)
            }
        }
    }

    private var brainCardStatusPillText: String {
        switch store.settings.effectiveBrainMode {
        case .offline:
            return "100% Local"
        case .gemini:
            if !store.networkMonitor.isOnline || store.handoffStatus == .offlineFallback {
                return "Offline Fallback"
            }
            return store.hasGeminiKey ? "Online · Gemini" : "Add API Key"
        case .auto:
            if !store.networkMonitor.isOnline || store.handoffStatus == .offlineFallback {
                return "Auto · Offline"
            }
            return store.hasGeminiKey ? "Auto · Ready" : "Add API Key"
        }
    }

    private func brainOptionCard(_ mode: BibBrainMode) -> some View {
        let isSelected = store.settings.effectiveBrainMode == mode
        let isDisabled = store.settings.offlineOnly && mode != .offline
        let tint: Color = switch mode {
        case .offline: Color(red: 0.30, green: 0.84, blue: 0.52)
        case .gemini: Color(red: 0.36, green: 0.78, blue: 1.0)
        case .auto: Color(red: 0.64, green: 0.68, blue: 1.0)
        }

        return Button {
            guard !isDisabled else { return }
            withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                store.selectBrainMode(mode)
            }
        } label: {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Image(systemName: mode.symbolName)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(isSelected ? tint : .white.opacity(0.60))
                    Spacer(minLength: 0)
                    Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 13))
                        .foregroundStyle(isSelected ? tint : .white.opacity(0.24))
                }
                Text(mode.title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.white.opacity(isDisabled ? 0.45 : 0.96))
                Text(mode.subtitle)
                    .font(.system(size: 10.5))
                    .foregroundStyle(.white.opacity(isDisabled ? 0.30 : 0.54))
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(11)
            .frame(maxWidth: .infinity, minHeight: 88, maxHeight: 88, alignment: .topLeading)
            .background(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(isSelected ? tint.opacity(0.16) : .white.opacity(0.04))
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .strokeBorder(
                                isSelected ? tint.opacity(0.75) : .white.opacity(0.10),
                                lineWidth: isSelected ? 1.15 : 0.8
                            )
                    )
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(isDisabled)
        .opacity(isDisabled ? 0.55 : 1)
        .accessibilityLabel("Brain mode \(mode.title)")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    // MARK: - 3. Brain & Models Tab (Top-Level Brain Picker + Local Tiers + Whisper + Cloud Details)

    private var modelsTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            // Live Offline / Online Handoff Banner (the demo story!)
            BibCloudHandoffBannerView(
                status: store.handoffStatus,
                isNetworkOnline: store.networkMonitor.isOnline,
                interfaceLabel: store.networkMonitor.interfaceLabel,
                providerLabel: store.settings.effectiveCloudModelLabel,
                fallbackCount: store.cloudFallbackCount,
                cloudAnswersCount: store.cloudAnswersCount
            )

            // Top-level Brain picker with Gemini model dropdown, Keychain key & Test connection
            brainPickerCard(alwaysShowGeminiSetup: true)

            BibSettingsSectionCard(
                title: "Local Models (Default · 100% Offline)",
                subtitle: "Private tasks, fast computer use, and voice always run on your Mac",
                trailingHeader: AnyView(
                    Button {
                        Task { await store.refreshModelsStatus() }
                    } label: {
                        HStack(spacing: 4) {
                            if store.isRefreshingModels {
                                ProgressView().controlSize(.mini)
                            } else {
                                Image(systemName: "arrow.clockwise")
                            }
                            Text("Check Disk")
                        }
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(.white.opacity(0.58))
                    }
                    .buttonStyle(.plain)
                )
            ) {
                let llmTiers: [(BibLocalModelTier, BibLocalModelInfo?)] = BibLocalModelTier.allCases.map { tier in
                    (tier, store.localModels.first(where: { $0.id == tier.rawValue }))
                }
                ForEach(Array(llmTiers.enumerated()), id: \.element.0.id) { idx, entry in
                    localTierRow(tier: entry.0, info: entry.1)
                    if idx < llmTiers.count - 1 {
                        BibSettingsDivider()
                    }
                }

                BibSettingsDivider()

                // Whisper large-v3-turbo live model manager row wired to DictationSettingsHook
                let whisperInfo = store.localModels.first(where: { $0.id == "whisper_large_v3_turbo" })
                let dictationHook = appState.dictationSettingsHook
                let modelStatus = appState.dictationModelStatus
                let selectedVariant = appState.dictationSettings.modelVariant
                VStack(alignment: .leading, spacing: 8) {
                    BibSettingsRow(
                        title: "Whisper large-v3-turbo",
                        subtitle: dictationModelRowSubtitle(status: modelStatus, fallbackInfo: whisperInfo),
                        symbolName: "waveform.badge.mic",
                        symbolTint: Color(red: 0.42, green: 0.78, blue: 1.0)
                    ) {
                        HStack(spacing: 8) {
                            Text(String(format: "%.0f MB", Double(selectedVariant.expectedBytes) / (1024 * 1024)))
                                .font(.system(size: 11, design: .monospaced))
                                .foregroundStyle(.white.opacity(0.45))
                                .fixedSize()
                            if case .downloading(_, let progress, _, _) = modelStatus {
                                BibStatusPill(
                                    text: "\(Int((progress * 100).rounded()))%",
                                    tint: Color(red: 0.36, green: 0.78, blue: 1.0)
                                )
                                .fixedSize()
                            } else if modelStatus.isReady {
                                BibStatusPill(
                                    text: "Ready",
                                    tint: Color(red: 0.30, green: 0.84, blue: 0.52)
                                )
                                .fixedSize()
                            } else {
                                BibStatusPill(
                                    text: whisperInfo?.statusBadge ?? "Not Downloaded",
                                    tint: whisperBadgeTint(info: whisperInfo)
                                )
                                .fixedSize()
                            }
                        }
                    }

                    HStack(spacing: 8) {
                        Picker("Quantization", selection: Binding(
                            get: { appState.dictationSettings.modelVariant },
                            set: { variant in dictationHook?.updateSettings { $0.modelVariant = variant } }
                        )) {
                            ForEach(WhisperModelVariant.allCases) { variant in
                                Text(variant.shortLabel).tag(variant)
                            }
                        }
                        .labelsHidden()
                        .frame(width: 132)

                        Spacer(minLength: 0)

                        if case .downloading = modelStatus {
                            Button("Cancel") {
                                dictationHook?.cancelModelDownload()
                            }
                            .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
                        } else if modelStatus.isReady {
                            Button("Unload GPU") {
                                Task { await dictationHook?.unloadWhisperEngine() }
                            }
                            .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
                        } else {
                            Button("Download \(selectedVariant.shortLabel)") {
                                Task { _ = try? await dictationHook?.ensureSelectedModelDownloaded() }
                            }
                            .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: true))
                            .disabled(store.settings.offlineOnly)
                        }
                    }
                    .padding(.leading, 50)
                    .padding(.trailing, 14)
                    .padding(.bottom, 10)

                    if case .downloading(_, let progress, let received, let total) = modelStatus {
                        HStack(spacing: 8) {
                            ProgressView(value: progress)
                                .progressViewStyle(.linear)
                                .tint(Color(red: 0.36, green: 0.78, blue: 1.0))
                            Text(verbatim: "\(received / (1024 * 1024)) / \(max(1, total / (1024 * 1024))) MB")
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(.white.opacity(0.62))
                                .fixedSize()
                        }
                        .padding(.leading, 50)
                        .padding(.trailing, 14)
                        .padding(.bottom, 10)
                    }
                }
            }

            BibSettingsSectionCard(
                title: "Cloud Privacy & Answer Badges",
                subtitle: "Screen context never leaves your Mac unless you opt in; cloud answers always show an Online badge"
            ) {
                BibSettingsToggleRow(
                    title: "Allow Screen Context for Cloud Answers",
                    subtitle: "OFF by default. Keep off unless you want screen titles included in cloud Q&A.",
                    symbolName: "rectangle.dashed.badge.record",
                    symbolTint: Color(red: 1.0, green: 0.56, blue: 0.32),
                    isOn: $store.settings.allowScreenContextToCloud,
                    isDisabled: store.settings.offlineOnly
                )

                BibSettingsDivider()

                // Source label preview
                BibSettingsRow(
                    title: "Answer Badges",
                    subtitle: "Every cloud reply displays an Online badge; local stays On this Mac"
                ) {
                    HStack(spacing: 6) {
                        HStack(spacing: 4) {
                            Image(systemName: "lock.fill").font(.system(size: 8.5, weight: .bold))
                            Text("On this Mac").font(.system(size: 10.5, weight: .semibold))
                        }
                        .foregroundStyle(.white.opacity(0.62))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(Capsule().fill(.white.opacity(0.08)))

                        HStack(spacing: 4) {
                            Image(systemName: "cloud.fill").font(.system(size: 8.5, weight: .bold))
                            Text("Online · \(store.settings.effectiveCloudModelLabel)")
                                .font(.system(size: 10.5, weight: .semibold))
                        }
                        .foregroundStyle(Color(red: 0.62, green: 0.86, blue: 1.0))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(Capsule().fill(Color(red: 0.28, green: 0.62, blue: 1.0).opacity(0.20)))
                    }
                }
            }

            BibSettingsSectionCard(
                title: "Demo",
                subtitle: "For showing BIP on stage; everyday use leaves these off"
            ) {
                BibSettingsToggleRow(
                    title: "Compare Base vs BIP",
                    subtitle: "Also runs each command on the untuned base model and shows the score under the notch. Slower. ⌥⌘C toggles it.",
                    symbolName: "rectangle.split.2x1",
                    symbolTint: Color(red: 1.0, green: 0.72, blue: 0.36),
                    isOn: $store.settings.compareModeEnabled
                )
            }
        }
    }

    private func localTierRow(tier: BibLocalModelTier, info: BibLocalModelInfo?) -> some View {
        let isSelected = store.settings.localModelTier == tier
        return Button {
            withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                store.settings.localModelTier = tier
            }
        } label: {
            HStack(spacing: 12) {
                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(isSelected ? Color(red: 0.34, green: 0.84, blue: 0.54) : .white.opacity(0.26))

                VStack(alignment: .leading, spacing: 2) {
                    Text(tier.title)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.94))
                    Text(info?.file_name ?? tier.subtitle)
                        .font(.system(size: 11))
                        .foregroundStyle(.white.opacity(0.46))
                }

                Spacer(minLength: 8)

                if let info {
                    Text(info.formattedSize)
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.44))
                }

                BibStatusPill(
                    text: info?.statusBadge ?? "Local",
                    tint: (info?.downloaded == true || info?.loaded == true)
                        ? Color(red: 0.32, green: 0.84, blue: 0.52)
                        : .white.opacity(0.45)
                )
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func dictationModelRowSubtitle(
        status: DictationModelStatus,
        fallbackInfo: BibLocalModelInfo?
    ) -> String {
        switch status {
        case .ready(let variant, let path):
            return "\(variant.shortLabel) ready · \(URL(fileURLWithPath: path).lastPathComponent)"
        case .downloading(let variant, let progress, _, _):
            return "Downloading \(variant.shortLabel) from ggerganov/whisper.cpp (\(Int((progress * 100).rounded()))%)…"
        case .notDownloaded(let variant):
            return store.settings.offlineOnly
                ? "Offline-Only Mode active · \(variant.filename) not cached locally"
                : "\(variant.filename) downloads automatically on first dictation"
        case .error(let msg):
            return msg
        }
    }

    private func whisperSubtitle(info: BibLocalModelInfo?) -> String {
        guard let info else {
            return "Multilingual local speech-to-text (DE / EN / TR)"
        }
        switch info.download_state {
        case "downloaded", "ready":
            return "Cached locally: \(info.file_name) (offline STT ready)"
        case "fallback_cached":
            return "Using cached \(info.file_name) · download large-v3-turbo for highest multilingual accuracy"
        default:
            return "Not cached yet · Apple on-device Speech handles offline STT automatically"
        }
    }

    private func whisperBadgeTint(info: BibLocalModelInfo?) -> Color {
        switch info?.download_state {
        case "downloaded", "ready": Color(red: 0.32, green: 0.84, blue: 0.52)
        case "fallback_cached": Color(red: 1.0, green: 0.68, blue: 0.24)
        default: .white.opacity(0.48)
        }
    }

    // MARK: - 4. Personality Tab

    private var personalityTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            BibSettingsSectionCard(
                title: "BIP Voice & Attitude",
                subtitle: "100% prompt-driven — safety & 2FA flows automatically drop all jokes"
            ) {
                BibSettingsToggleRow(
                    title: "Spicy Mode",
                    subtitle: store.settings.spicyMode
                        ? "Cocky-genius sidekick with playful roasts and natural swearing"
                        : "Clean mode: same sharp wit and roasting, zero profanity",
                    symbolName: "flame.fill",
                    symbolTint: store.settings.spicyMode
                        ? Color(red: 1.0, green: 0.48, blue: 0.28)
                        : Color(red: 0.42, green: 0.78, blue: 1.0),
                    isOn: $store.settings.spicyMode
                )

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Roast Level",
                    subtitle: "How hard BIP roasts your bugs, builds, and bad habits",
                    symbolName: "gauge.with.needle.fill",
                    symbolTint: Color(red: 1.0, green: 0.62, blue: 0.24)
                ) {
                    Picker("", selection: $store.settings.roastLevel) {
                        ForEach(BibRoastLevel.allCases) { level in
                            Text(level.title).tag(level)
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.segmented)
                    .frame(width: 230)
                    .disabled(!store.settings.spicyMode)
                }
                .opacity(store.settings.spicyMode ? 1 : 0.48)
            }

            // Live sample quote card
            BibSettingsSectionCard(title: "Preview") {
                HStack(alignment: .top, spacing: 12) {
                    PlovGhostBuddyView(
                        size: 32,
                        posture: store.settings.spicyMode ? .happy : .idle,
                        tracksGlobalCursor: false,
                        animateContinuously: false
                    )
                    VStack(alignment: .leading, spacing: 4) {
                        Text(store.settings.spicyMode ? "BIP · \(store.settings.roastLevel.title)" : "BIP · Clean Mode")
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.55))
                        Text(
                            store.settings.spicyMode
                                ? store.settings.roastLevel.sampleLine
                                : "\"File, Export, done. Calling it v14_FINAL is an ambitious lie, we both know v15 is coming.\""
                        )
                        .font(.system(size: 13.5, weight: .medium))
                        .foregroundStyle(.white.opacity(0.92))
                        .fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer(minLength: 0)
                }
                .padding(14)
            }
        }
    }

    // MARK: - 5. Safety Tab

    private var safetyTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            BibSettingsSectionCard(
                title: "Action Guardrails",
                subtitle: "BIP points first and never executes destructive actions without confirmation"
            ) {
                BibSettingsRow(
                    title: "Action Approval",
                    subtitle: store.settings.approvalPolicy.subtitle,
                    symbolName: "checkmark.shield.fill",
                    symbolTint: Color(red: 0.34, green: 0.84, blue: 0.54)
                ) {
                    Picker("", selection: $store.settings.approvalPolicy) {
                        ForEach(BibApprovalPolicy.allCases, id: \.self) { policy in
                            Text(policy.title).tag(policy)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 186)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Vonage 2FA Phone",
                    subtitle: "Optional SMS number for high-risk 2FA when online (local PIN offline)",
                    symbolName: "phone.badge.checkmark",
                    symbolTint: Color(red: 0.64, green: 0.72, blue: 1.0)
                ) {
                    settingsTextField("+49...", text: $store.settings.vonagePhone, monospaced: true)
                }

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Dry-Run Mode",
                    subtitle: "Highlight targets and preview actions visually without clicking or typing",
                    symbolName: "eye.fill",
                    symbolTint: Color(red: 1.0, green: 0.68, blue: 0.24),
                    isOn: $store.settings.dryRun
                )
            }

            BibSettingsSectionCard(
                title: "Browser Mode",
                subtitle: "Safari and Chrome. Clicks, fills and submits always show an approval card"
            ) {
                BibSettingsToggleRow(
                    title: "Control Safari & Chrome",
                    subtitle: store.settings.offlineOnly
                        ? "Offline-Only Mode is on: BIP reads, scrolls and summarizes open pages but opens nothing new"
                        : "Open sites, search, scroll, find, switch tabs, read and fill pages",
                    symbolName: "safari.fill",
                    symbolTint: Color(red: 0.38, green: 0.76, blue: 1.0),
                    isOn: $store.settings.browserModeEnabled
                )

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Form Name",
                    subtitle: "Used for \"fill this form with my name\". Empty uses your macOS account name",
                    symbolName: "person.text.rectangle",
                    symbolTint: Color(red: 0.64, green: 0.72, blue: 1.0)
                ) {
                    settingsTextField("Your name", text: $store.settings.browserProfileName, monospaced: false)
                        .disabled(!store.settings.browserModeEnabled)
                }

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Form Email",
                    subtitle: "Only filled into email fields you approve. Passwords and card numbers are never typed",
                    symbolName: "envelope",
                    symbolTint: Color(red: 0.64, green: 0.72, blue: 1.0)
                ) {
                    settingsTextField("name@example.com", text: $store.settings.browserProfileEmail, monospaced: true)
                        .disabled(!store.settings.browserModeEnabled)
                }
            }
        }
    }

    private func settingsTextField(_ placeholder: String, text: Binding<String>, monospaced: Bool) -> some View {
        TextField(placeholder, text: text)
            .textFieldStyle(.plain)
            .font(.system(size: 12.5, design: monospaced ? .monospaced : .default))
            .foregroundStyle(.white)
            .autocorrectionDisabled()
            .padding(.horizontal, 10)
            .frame(width: 176, height: 28)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(.black.opacity(0.28))
                    .overlay(
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .strokeBorder(.white.opacity(0.14), lineWidth: 0.8)
                    )
            )
    }

    // MARK: - 6. Privacy & Partners Tab

    private var privacyPartnersTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            BibSettingsSectionCard(
                title: "Network & Data Controls",
                subtitle: "Local offline processing is always the default"
            ) {
                BibSettingsToggleRow(
                    title: "Offline-Only Mode",
                    subtitle: "Hard kill switch: blocks Cloud Brain, Tavily, online voice, and cloud sync (0 bytes egress)",
                    symbolName: "airplane",
                    symbolTint: store.settings.offlineOnly
                        ? Color(red: 0.30, green: 0.86, blue: 0.54)
                        : Color(red: 0.42, green: 0.78, blue: 1.0),
                    isOn: $store.settings.offlineOnly
                )

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "Tavily Web Research",
                    subtitle: store.settings.offlineOnly
                        ? "Disabled while Offline-Only Mode is active"
                        : "Opt-in PII-scrubbed factual search when online",
                    symbolName: "magnifyingglass.circle.fill",
                    symbolTint: Color(red: 0.38, green: 0.76, blue: 1.0),
                    isOn: $store.settings.tavilyEnabled,
                    isDisabled: store.settings.offlineOnly
                )

                BibSettingsDivider()

                BibSettingsToggleRow(
                    title: "ClickHouse Action Memory (chDB)",
                    subtitle: "Store local action traces & time-saved analytics on this Mac (\(store.memoryTotalActions) entries)",
                    symbolName: "cylinder.split.1x2.fill",
                    symbolTint: Color(red: 0.98, green: 0.78, blue: 0.28),
                    isOn: $store.settings.clickhouseMemoryEnabled
                )

                BibSettingsDivider()

                BibSettingsRow(
                    title: "Clear Local Memory",
                    subtitle: store.memoryActionNotice ?? "Erase stored actions and Distil traces from embedded \(store.memoryEngineLabel)",
                    symbolName: "trash",
                    symbolTint: Color(red: 1.0, green: 0.44, blue: 0.42)
                ) {
                    Button {
                        showingClearMemoryConfirm = true
                    } label: {
                        if store.isClearingMemory {
                            ProgressView().controlSize(.mini)
                        } else {
                            Text("Clear Memory")
                        }
                    }
                    .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false, tint: Color(red: 1.0, green: 0.48, blue: 0.45)))
                    .disabled(store.isClearingMemory)
                    .confirmationDialog(
                        "Clear local ClickHouse memory?",
                        isPresented: $showingClearMemoryConfirm,
                        titleVisibility: .visible
                    ) {
                        Button("Clear All Actions", role: .destructive) {
                            store.clearClickHouseMemory()
                        }
                        Button("Cancel", role: .cancel) {}
                    } message: {
                        Text("This removes all saved action history and local traces from chDB.")
                    }
                }
            }

            BibSettingsSectionCard(title: "Integrated Partners") {
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    partnerChip(name: "Distil Labs", role: "Local 2B Decision SLM", local: true)
                    partnerChip(name: "ClickHouse chDB", role: "Embedded Action Memory", local: true)
                    partnerChip(name: "Gradium Voice", role: "Phonon Offline / Realtime", local: true)
                    partnerChip(name: "Tavily", role: "Opt-In Web Search", local: false)
                    partnerChip(name: "Vonage Verify", role: "2FA Safety Gate", local: false)
                    partnerChip(name: "Anthropic / Gemini", role: "Optional Cloud Brain", local: false)
                }
                .padding(12)
            }
        }
    }

    private func partnerChip(name: String, role: String, local: Bool) -> some View {
        HStack(spacing: 8) {
            Circle()
                .fill(local ? Color(red: 0.30, green: 0.84, blue: 0.52) : Color(red: 0.42, green: 0.76, blue: 1.0))
                .frame(width: 6, height: 6)
            VStack(alignment: .leading, spacing: 1) {
                Text(name)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.92))
                Text(role)
                    .font(.system(size: 10.5))
                    .foregroundStyle(.white.opacity(0.46))
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(.white.opacity(0.04))
                .overlay(
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .strokeBorder(.white.opacity(0.08), lineWidth: 0.6)
                )
        )
    }

    // MARK: - 7. History Tab

    private var historyTab: some View {
        let filtered = store.historyItems.filter { item in
            switch historyFilter {
            case .all: true
            case .local: !item.isOnline
            case .online: item.isOnline
            }
        }

        return VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                Picker("", selection: $historyFilter) {
                    ForEach(HistoryFilter.allCases, id: \.self) { f in
                        Text(f.rawValue).tag(f)
                    }
                }
                .labelsHidden()
                .pickerStyle(.segmented)
                .frame(width: 190)

                Spacer(minLength: 0)

                Text(verbatim: "\(filtered.count) actions")
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.48))

                Button {
                    Task { await store.refreshHistory() }
                } label: {
                    if store.isRefreshingHistory {
                        ProgressView().controlSize(.mini)
                    } else {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 12, weight: .semibold))
                    }
                }
                .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
            }

            if filtered.isEmpty {
                VStack(spacing: 8) {
                    Image(systemName: "clock.arrow.circlepath")
                        .font(.system(size: 26))
                        .foregroundStyle(.white.opacity(0.28))
                    Text("No recorded actions yet")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.76))
                    Text("Ask BIP something with \(store.settings.pushToTalkHotkey.displayString) or \(store.settings.commandHUDHotkey.displayString) — recent actions appear here.")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.white.opacity(0.45))
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 42)
                .background(
                    RoundedRectangle(cornerRadius: 13, style: .continuous)
                        .fill(.white.opacity(0.04))
                        .overlay(
                            RoundedRectangle(cornerRadius: 13, style: .continuous)
                                .strokeBorder(.white.opacity(0.08), lineWidth: 0.8)
                        )
                )
            } else {
                BibSettingsSectionCard(title: "Recent Actions") {
                    ForEach(Array(filtered.enumerated()), id: \.element.id) { idx, item in
                        historyRow(item)
                        if idx < filtered.count - 1 {
                            BibSettingsDivider()
                        }
                    }
                }
            }

            let dictations = appState.dictationSettingsHook?.history ?? []
            if !dictations.isEmpty {
                BibSettingsSectionCard(
                    title: "Recent Dictations (Whisper)",
                    trailingHeader: AnyView(
                        Button("Clear") {
                            appState.dictationSettingsHook?.clearHistory()
                        }
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(.white.opacity(0.55))
                        .buttonStyle(.plain)
                    )
                ) {
                    ForEach(Array(dictations.prefix(10).enumerated()), id: \.element.id) { idx, entry in
                        HStack(alignment: .center, spacing: 10) {
                            Image(systemName: entry.routedToBib ? "sparkles" : "waveform")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(Color(red: 0.42, green: 0.78, blue: 1.0))
                                .frame(width: 18)

                            VStack(alignment: .leading, spacing: 2) {
                                Text(entry.text)
                                    .font(.system(size: 12.5, weight: .medium))
                                    .foregroundStyle(.white.opacity(0.92))
                                    .lineLimit(2)
                                HStack(spacing: 6) {
                                    if let appName = entry.targetAppName {
                                        Text(appName)
                                            .font(.system(size: 10.5, weight: .medium))
                                            .foregroundStyle(.white.opacity(0.52))
                                        Text("·").foregroundStyle(.white.opacity(0.30))
                                    }
                                    Text(entry.language.uppercased())
                                        .font(.system(size: 10, weight: .semibold, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.48))
                                    Text("·").foregroundStyle(.white.opacity(0.30))
                                    Text(verbatim: "\(entry.endToEndMs) ms")
                                        .font(.system(size: 10.5, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.46))
                                }
                            }
                            Spacer(minLength: 8)
                            Button("Copy") {
                                appState.dictationSettingsHook?.copyHistoryEntry(entry.id)
                            }
                            .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 9)
                        if idx < min(10, dictations.count) - 1 {
                            BibSettingsDivider()
                        }
                    }
                }
            }
        }
    }

    private func historyRow(_ item: BibHistoryItem) -> some View {
        HStack(alignment: .center, spacing: 10) {
            Circle()
                .fill(item.isOnline ? Color(red: 0.36, green: 0.78, blue: 1.0) : Color(red: 0.30, green: 0.84, blue: 0.52))
                .frame(width: 7, height: 7)

            VStack(alignment: .leading, spacing: 2) {
                Text(item.prompt.isEmpty ? item.action : item.prompt)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(.white.opacity(0.92))
                    .lineLimit(1)

                HStack(spacing: 6) {
                    Text(item.app_name)
                        .font(.system(size: 10.5, weight: .medium))
                        .foregroundStyle(.white.opacity(0.52))
                    Text("·")
                        .foregroundStyle(.white.opacity(0.30))
                    Text(item.action)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.46))
                    if !item.ts.isEmpty {
                        Text("·")
                            .foregroundStyle(.white.opacity(0.30))
                        Text(String(item.ts.prefix(19)).replacingOccurrences(of: "T", with: " "))
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.36))
                    }
                }
            }

            Spacer(minLength: 8)

            VStack(alignment: .trailing, spacing: 3) {
                BibStatusPill(
                    text: item.isOnline ? "Online" : "Local",
                    tint: item.isOnline
                        ? Color(red: 0.42, green: 0.80, blue: 1.0)
                        : Color(red: 0.32, green: 0.84, blue: 0.52)
                )
                Text(verbatim: "\(Int(item.latency_ms.rounded())) ms · \(item.bytes_sent_cloud) B")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.40))
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 9)
    }

    // MARK: - 8. Info Tab

    private var infoTab: some View {
        VStack(alignment: .leading, spacing: 18) {
            BibSettingsSectionCard(title: "About BIP") {
                HStack(spacing: 14) {
                    PlovGhostBuddyView(size: 46, posture: .happy, tracksGlobalCursor: false, animateContinuously: false)
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 8) {
                            Text("BIP")
                                .font(.system(size: 17, weight: .bold, design: .rounded))
                                .foregroundStyle(.white)
                            BibStatusPill(text: "v0.3.0", tint: .white.opacity(0.75))
                        }
                        Text("Offline-first macOS notch AI cursor buddy running locally on Apple Silicon, with optional Cloud Brain handoff.")
                            .font(.system(size: 12))
                            .foregroundStyle(.white.opacity(0.58))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer(minLength: 0)
                }
                .padding(14)

                BibSettingsDivider()

                BibSettingsRow(title: "Engine Status", subtitle: appState.engineBaseURL.absoluteString) {
                    BibStatusPill(
                        text: appState.connectionState.rawValue,
                        tint: appState.connectionState == .connected
                            ? Color(red: 0.32, green: 0.84, blue: 0.52)
                            : Color(red: 1.0, green: 0.66, blue: 0.22)
                    )
                }

                BibSettingsDivider()

                BibSettingsRow(title: "Quick Actions") {
                    HStack(spacing: 8) {
                        Button("Open Control Room") {
                            onOpenFullHUD()
                        }
                        .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false))

                        Button("Reset Settings") {
                            showingResetConfirm = true
                        }
                        .buttonStyle(BibSettingsSmallButtonStyle(isPrimary: false, tint: Color(red: 1.0, green: 0.52, blue: 0.48)))
                        .confirmationDialog(
                            "Reset all BIP settings to defaults?",
                            isPresented: $showingResetConfirm,
                            titleVisibility: .visible
                        ) {
                            Button("Reset Settings", role: .destructive) {
                                store.resetAllSettings()
                            }
                            Button("Cancel", role: .cancel) {}
                        } message: {
                            Text("API keys in macOS Keychain are not removed.")
                        }
                    }
                }
            }

            BibSettingsSectionCard(
                title: "Open-Source Licenses & Credits",
                subtitle: "Full license texts live in THIRD_PARTY_NOTICES.md"
            ) {
                licenseRow(name: "codenotch", license: "MIT", detail: "MacBook notch window architecture and edge placement")
                BibSettingsDivider()
                licenseRow(name: "clicky", license: "MIT", detail: "Menu bar companion shell & click-through overlay pattern")
                BibSettingsDivider()
                licenseRow(name: "bot-avatars & border-beam", license: "MIT", detail: "Ghost avatar & state-coded border beam aesthetics")
                BibSettingsDivider()
                licenseRow(name: "Handy", license: "MIT", detail: "Compact desktop settings layout inspiration")
                BibSettingsDivider()
                licenseRow(name: "Qwen3 / Qwen3.5 & Gradium Phonon", license: "Apache-2.0", detail: "Local on-device language and speech synthesis models")
            }
        }
    }

    private func licenseRow(name: String, license: String, detail: String) -> some View {
        BibSettingsRow(title: name, subtitle: detail) {
            BibStatusPill(text: license, tint: .white.opacity(0.64))
        }
    }
}

// MARK: - Small Glass Button Style

private struct BibSettingsSmallButtonStyle: ButtonStyle {
    var isPrimary: Bool
    var tint: Color = .white

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 11.5, weight: .semibold))
            .foregroundStyle(isPrimary ? Color.black.opacity(0.90) : tint.opacity(0.90))
            .padding(.horizontal, 11)
            .frame(height: 28)
            .background(
                RoundedRectangle(cornerRadius: 7.5, style: .continuous)
                    .fill(
                        isPrimary
                            ? Color.white.opacity(configuration.isPressed ? 0.78 : 0.94)
                            : tint.opacity(configuration.isPressed ? 0.22 : 0.12)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 7.5, style: .continuous)
                            .strokeBorder(tint.opacity(isPrimary ? 0 : 0.18), lineWidth: 0.7)
                    )
            )
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
    }
}
