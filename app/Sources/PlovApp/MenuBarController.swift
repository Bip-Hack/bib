import AppKit
import PlovCore

/// Menu bar `NSStatusItem` + global/local hotkey controller modeled cleanly after
/// Clicky's menu bar architecture (MIT).
@MainActor
final class MenuBarController: NSObject, NSMenuDelegate {
    private let state: PlovAppState
    private let onAskPlovik: @MainActor () -> Void
    private let onOptionSpaceDown: @MainActor () -> Void
    private let onOptionSpaceUp: @MainActor () -> Void
    private let onLassoHotkeyDown: @MainActor () -> Void
    private let onLassoHotkeyUp: @MainActor () -> Void
    private let onTalkMicTapped: @MainActor () -> Void
    private let onToggleVoiceOutput: @MainActor () -> Void
    private let onToggleSpicyMode: @MainActor () -> Void
    private let onToggleCompareMode: @MainActor () -> Void
    private let onPreviewCompare: @MainActor () -> Void
    private let onResetCompareScoreboard: @MainActor () -> Void
    private let onToggleBuddy: @MainActor () -> Void
    private let onSelectDockMode: @MainActor (NotchDockMode) -> Void
    private let onToggleSimulateNotch: @MainActor () -> Void
    private let onToggleNotchExpand: @MainActor () -> Void
    private let onSelectNotchEdge: @MainActor (NotchEdge) -> Void
    private let currentNotchEdge: @MainActor () -> NotchEdge
    private let onCycleDemoBeam: @MainActor () -> Void
    private let onPreviewTeachGuide: @MainActor () -> Void
    private let onPreviewLassoDemo: @MainActor () -> Void
    private let onPreviewGlassPanel: @MainActor () -> Void
    private let onAdvanceTeachStep: @MainActor () -> Void
    private let onClearBeam: @MainActor () -> Void
    private let onOpenFullHUD: @MainActor () -> Void
    private let onOpenSettings: @MainActor () -> Void
    private let onReloadBuddy: @MainActor () -> Void
    private let onResetBuddyPosition: @MainActor () -> Void
    private let settingsProvider: @MainActor () -> BibSettings

    private var statusItem: NSStatusItem?
    private let menu = NSMenu()
    private var statusSummaryItem: NSMenuItem?
    private var talkToBibItem: NSMenuItem?
    private var toggleVoiceItem: NSMenuItem?
    private var toggleSpicyItem: NSMenuItem?
    private var toggleCompareItem: NSMenuItem?
    private var resetCompareItem: NSMenuItem?
    private var toggleBuddyItem: NSMenuItem?
    private var toggleNotchExpandItem: NSMenuItem?
    private var dockInNotchItem: NSMenuItem?
    private var floatingWindowItem: NSMenuItem?
    private var simulateNotchItem: NSMenuItem?
    private var notchEdgeItems: [NotchEdge: NSMenuItem] = [:]
    private var demoBeamItem: NSMenuItem?
    private var nextTeachStepItem: NSMenuItem?
    private var clearBeamItem: NSMenuItem?

    private var globalKeyMonitor: Any?
    private var localKeyMonitor: Any?
    private var globalKeyUpMonitor: Any?
    private var localKeyUpMonitor: Any?
    private var globalFlagsMonitor: Any?
    private var localFlagsMonitor: Any?
    private var optionSpaceIsDown: Bool = false
    private var ctrlOptionLassoIsDown: Bool = false

    init(
        state: PlovAppState,
        onAskPlovik: @escaping @MainActor () -> Void,
        onOptionSpaceDown: @escaping @MainActor () -> Void,
        onOptionSpaceUp: @escaping @MainActor () -> Void,
        onLassoHotkeyDown: @escaping @MainActor () -> Void = {},
        onLassoHotkeyUp: @escaping @MainActor () -> Void = {},
        onTalkMicTapped: @escaping @MainActor () -> Void,
        onToggleVoiceOutput: @escaping @MainActor () -> Void,
        onToggleSpicyMode: @escaping @MainActor () -> Void = {},
        onToggleCompareMode: @escaping @MainActor () -> Void = {},
        onPreviewCompare: @escaping @MainActor () -> Void = {},
        onResetCompareScoreboard: @escaping @MainActor () -> Void = {},
        onToggleBuddy: @escaping @MainActor () -> Void,
        onSelectDockMode: @escaping @MainActor (NotchDockMode) -> Void,
        onToggleSimulateNotch: @escaping @MainActor () -> Void,
        onToggleNotchExpand: @escaping @MainActor () -> Void,
        onSelectNotchEdge: @escaping @MainActor (NotchEdge) -> Void = { _ in },
        currentNotchEdge: @escaping @MainActor () -> NotchEdge = { .top },
        onCycleDemoBeam: @escaping @MainActor () -> Void,
        onPreviewTeachGuide: @escaping @MainActor () -> Void,
        onPreviewLassoDemo: @escaping @MainActor () -> Void = {},
        onPreviewGlassPanel: @escaping @MainActor () -> Void,
        onAdvanceTeachStep: @escaping @MainActor () -> Void,
        onClearBeam: @escaping @MainActor () -> Void,
        onOpenFullHUD: @escaping @MainActor () -> Void,
        onOpenSettings: @escaping @MainActor () -> Void = {},
        onReloadBuddy: @escaping @MainActor () -> Void,
        onResetBuddyPosition: @escaping @MainActor () -> Void,
        settingsProvider: @escaping @MainActor () -> BibSettings = { BibSettings() }
    ) {
        self.state = state
        self.onAskPlovik = onAskPlovik
        self.onOptionSpaceDown = onOptionSpaceDown
        self.onOptionSpaceUp = onOptionSpaceUp
        self.onLassoHotkeyDown = onLassoHotkeyDown
        self.onLassoHotkeyUp = onLassoHotkeyUp
        self.onTalkMicTapped = onTalkMicTapped
        self.onToggleVoiceOutput = onToggleVoiceOutput
        self.onToggleSpicyMode = onToggleSpicyMode
        self.onToggleCompareMode = onToggleCompareMode
        self.onPreviewCompare = onPreviewCompare
        self.onResetCompareScoreboard = onResetCompareScoreboard
        self.onToggleBuddy = onToggleBuddy
        self.onSelectDockMode = onSelectDockMode
        self.onToggleSimulateNotch = onToggleSimulateNotch
        self.onToggleNotchExpand = onToggleNotchExpand
        self.onSelectNotchEdge = onSelectNotchEdge
        self.currentNotchEdge = currentNotchEdge
        self.onCycleDemoBeam = onCycleDemoBeam
        self.onPreviewTeachGuide = onPreviewTeachGuide
        self.onPreviewLassoDemo = onPreviewLassoDemo
        self.onPreviewGlassPanel = onPreviewGlassPanel
        self.onAdvanceTeachStep = onAdvanceTeachStep
        self.onClearBeam = onClearBeam
        self.onOpenFullHUD = onOpenFullHUD
        self.onOpenSettings = onOpenSettings
        self.onReloadBuddy = onReloadBuddy
        self.onResetBuddyPosition = onResetBuddyPosition
        self.settingsProvider = settingsProvider
        super.init()
    }

    func start() {
        createStatusItem()
        installHotkeyMonitors()
    }

    func stop() {
        for monitor in [
            globalKeyMonitor,
            localKeyMonitor,
            globalKeyUpMonitor,
            localKeyUpMonitor,
            globalFlagsMonitor,
            localFlagsMonitor,
        ] {
            if let monitor {
                NSEvent.removeMonitor(monitor)
            }
        }
        globalKeyMonitor = nil
        localKeyMonitor = nil
        globalKeyUpMonitor = nil
        localKeyUpMonitor = nil
        globalFlagsMonitor = nil
        localFlagsMonitor = nil
        optionSpaceIsDown = false
        ctrlOptionLassoIsDown = false
        if let statusItem {
            NSStatusBar.system.removeStatusItem(statusItem)
            self.statusItem = nil
        }
    }

    // MARK: - Menu Bar Setup

    private func createStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = item.button {
            button.image = makePlovStatusIcon()
            button.image?.isTemplate = true
            button.toolTip = "Bib Local AI Buddy"
        }

        menu.delegate = self
        buildMenuItems()
        item.menu = menu
        statusItem = item
    }

    private func buildMenuItems() {
        menu.removeAllItems()

        let summary = NSMenuItem(title: "Bib · Starting...", action: nil, keyEquivalent: "")
        summary.isEnabled = false
        menu.addItem(summary)
        statusSummaryItem = summary

        menu.addItem(.separator())

        let askPlovik = NSMenuItem(
            title: "Ask Bib... (Tap ⌥Space / ⌥⌘P)",
            action: #selector(handleAskPlovik),
            keyEquivalent: "p"
        )
        askPlovik.keyEquivalentModifierMask = [.option, .command]
        askPlovik.target = self
        menu.addItem(askPlovik)

        let talkToBib = NSMenuItem(
            title: "Talk to Bib (Hold ⌥Space)",
            action: #selector(handleTalkMicTapped),
            keyEquivalent: ""
        )
        talkToBib.target = self
        menu.addItem(talkToBib)
        talkToBibItem = talkToBib

        let toggleVoice = NSMenuItem(
            title: "Voice Output: ON (Phonon)",
            action: #selector(handleToggleVoiceOutput),
            keyEquivalent: "v"
        )
        toggleVoice.keyEquivalentModifierMask = [.option, .command]
        toggleVoice.target = self
        menu.addItem(toggleVoice)
        toggleVoiceItem = toggleVoice

        let toggleSpicy = NSMenuItem(
            title: "Bib Tone: Spicy (1-Click Clean)",
            action: #selector(handleToggleSpicyMode),
            keyEquivalent: "s"
        )
        toggleSpicy.keyEquivalentModifierMask = [.option, .command]
        toggleSpicy.target = self
        menu.addItem(toggleSpicy)
        toggleSpicyItem = toggleSpicy

        let toggleCompare = NSMenuItem(
            title: "Compare Mode: Base vs Bib (⌥⌘C)",
            action: #selector(handleToggleCompareMode),
            keyEquivalent: "c"
        )
        toggleCompare.keyEquivalentModifierMask = [.option, .command]
        toggleCompare.target = self
        menu.addItem(toggleCompare)
        toggleCompareItem = toggleCompare

        let previewCompare = NSMenuItem(
            title: "Preview Base vs Bib Overlay",
            action: #selector(handlePreviewCompare),
            keyEquivalent: ""
        )
        previewCompare.target = self
        menu.addItem(previewCompare)

        let resetCompare = NSMenuItem(
            title: "Reset Compare Scoreboard",
            action: #selector(handleResetCompareScoreboard),
            keyEquivalent: ""
        )
        resetCompare.target = self
        menu.addItem(resetCompare)
        resetCompareItem = resetCompare

        let toggleBuddy = NSMenuItem(
            title: "Hide Buddy",
            action: #selector(handleToggleBuddy),
            keyEquivalent: "b"
        )
        toggleBuddy.keyEquivalentModifierMask = [.option, .command]
        toggleBuddy.target = self
        menu.addItem(toggleBuddy)
        toggleBuddyItem = toggleBuddy

        let toggleNotchExpand = NSMenuItem(
            title: "Open Bib's Notch",
            action: #selector(handleToggleNotchExpand),
            keyEquivalent: "n"
        )
        toggleNotchExpand.keyEquivalentModifierMask = [.option, .command]
        toggleNotchExpand.target = self
        menu.addItem(toggleNotchExpand)
        toggleNotchExpandItem = toggleNotchExpand

        menu.addItem(.separator())

        let dockInNotch = NSMenuItem(
            title: "Dock in Notch",
            action: #selector(handleSelectNotchDock),
            keyEquivalent: ""
        )
        dockInNotch.target = self
        menu.addItem(dockInNotch)
        dockInNotchItem = dockInNotch

        let edgeMenu = NSMenu()
        for edge in NotchEdge.allCases {
            let item = NSMenuItem(
                title: edge.title,
                action: #selector(handleSelectNotchEdge(_:)),
                keyEquivalent: ""
            )
            item.target = self
            item.representedObject = edge.rawValue
            edgeMenu.addItem(item)
            notchEdgeItems[edge] = item
        }
        let edgeParent = NSMenuItem(title: "Notch Edge", action: nil, keyEquivalent: "")
        edgeParent.submenu = edgeMenu
        menu.addItem(edgeParent)

        let floatingWindow = NSMenuItem(
            title: "Floating Window",
            action: #selector(handleSelectFloatingWindow),
            keyEquivalent: ""
        )
        floatingWindow.target = self
        menu.addItem(floatingWindow)
        floatingWindowItem = floatingWindow

        let simulateNotch = NSMenuItem(
            title: "Simulate Notch (Preview)",
            action: #selector(handleToggleSimulateNotch),
            keyEquivalent: ""
        )
        simulateNotch.target = self
        menu.addItem(simulateNotch)
        simulateNotchItem = simulateNotch

        menu.addItem(.separator())

        let demoBeam = NSMenuItem(
            title: "Cycle Demo BorderBeam Preview",
            action: #selector(handleCycleDemoBeam),
            keyEquivalent: "d"
        )
        demoBeam.keyEquivalentModifierMask = [.option, .command]
        demoBeam.target = self
        menu.addItem(demoBeam)
        demoBeamItem = demoBeam

        let previewTeach = NSMenuItem(
            title: "Preview Teach Mode Guide (⌥⌘T)",
            action: #selector(handlePreviewTeachGuide),
            keyEquivalent: "t"
        )
        previewTeach.keyEquivalentModifierMask = [.option, .command]
        previewTeach.target = self
        menu.addItem(previewTeach)

        let previewLasso = NSMenuItem(
            title: "Preview Spatial Lasso (Hold ⌃⌥ / ⌥⌘L)",
            action: #selector(handlePreviewLassoDemo),
            keyEquivalent: "l"
        )
        previewLasso.keyEquivalentModifierMask = [.option, .command]
        previewLasso.target = self
        menu.addItem(previewLasso)

        let previewPanel = NSMenuItem(
            title: "Preview Glass Panel (⌥⌘G)",
            action: #selector(handlePreviewGlassPanel),
            keyEquivalent: "g"
        )
        previewPanel.keyEquivalentModifierMask = [.option, .command]
        previewPanel.target = self
        menu.addItem(previewPanel)

        let nextTeachStep = NSMenuItem(
            title: "Next Teach Step",
            action: #selector(handleAdvanceTeachStep),
            keyEquivalent: ""
        )
        nextTeachStep.target = self
        menu.addItem(nextTeachStep)
        nextTeachStepItem = nextTeachStep

        let clearBeam = NSMenuItem(
            title: "Clear Drawings & Beam (Esc)",
            action: #selector(handleClearBeam),
            keyEquivalent: ""
        )
        clearBeam.target = self
        menu.addItem(clearBeam)
        clearBeamItem = clearBeam

        menu.addItem(.separator())

        let openSettings = NSMenuItem(
            title: "Settings…",
            action: #selector(handleOpenSettings),
            keyEquivalent: ","
        )
        openSettings.keyEquivalentModifierMask = [.command]
        openSettings.target = self
        menu.addItem(openSettings)

        let openHUD = NSMenuItem(
            title: "Open Full HUD in Browser",
            action: #selector(handleOpenFullHUD),
            keyEquivalent: "h"
        )
        openHUD.keyEquivalentModifierMask = [.option, .command]
        openHUD.target = self
        menu.addItem(openHUD)

        let reloadBuddy = NSMenuItem(
            title: "Reload Buddy Overlay",
            action: #selector(handleReloadBuddy),
            keyEquivalent: "r"
        )
        reloadBuddy.keyEquivalentModifierMask = [.option, .command]
        reloadBuddy.target = self
        menu.addItem(reloadBuddy)

        let resetPosition = NSMenuItem(
            title: "Reset Buddy Position",
            action: #selector(handleResetPosition),
            keyEquivalent: ""
        )
        resetPosition.target = self
        menu.addItem(resetPosition)

        menu.addItem(.separator())

        let quitItem = NSMenuItem(
            title: "Quit Bib",
            action: #selector(handleQuit),
            keyEquivalent: "q"
        )
        quitItem.target = self
        menu.addItem(quitItem)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        let latencyPart = state.latencyMs.map { " · \($0) ms" } ?? ""
        let voicePart = state.isVoiceEnabled ? "Voice ON" : "Voice OFF"
        let tonePart = state.isSpicyMode ? "Spicy" : "Clean"
        let cloudPart: String = switch state.cloudHandoffStatus {
        case .cloudOnline, .resumedOnline: " · Cloud Online"
        case .offlineFallback: " · Offline Fallback"
        default: ""
        }
        statusSummaryItem?.title = "\(state.connectionState.rawValue) · \(state.activeModelTier)\(cloudPart) · \(tonePart) · \(voicePart)\(latencyPart)"

        talkToBibItem?.title = state.isVoiceListening
            ? "Stop Listening & Send to Bib"
            : "Talk to Bib (Hold ⌥Space)"
        talkToBibItem?.state = state.isVoiceListening ? .on : .off

        if state.isVoiceEnabled {
            let speakingSuffix = state.isVoiceSpeaking ? " · Speaking..." : ""
            toggleVoiceItem?.title = "Voice Output: ON (\(state.voiceProviderShortLabel))\(speakingSuffix)"
            toggleVoiceItem?.state = .on
        } else {
            toggleVoiceItem?.title = "Voice Output: OFF (Muted)"
            toggleVoiceItem?.state = .off
        }

        if state.isSpicyMode {
            toggleSpicyItem?.title = "Bib Tone: Spicy (Click for Jury-Safe Clean)"
            toggleSpicyItem?.state = .on
        } else {
            toggleSpicyItem?.title = "Bib Tone: Clean (Jury-Safe)"
            toggleSpicyItem?.state = .off
        }

        let sb = state.compareScoreboard
        let scoreSuffix = sb.rounds > 0 ? " · Base \(sb.baseCorrect)/\(sb.rounds) vs Bib \(sb.bibCorrect)/\(sb.rounds)" : ""
        toggleCompareItem?.title = state.isCompareModeEnabled
            ? "Compare Mode: Base vs Bib ON\(scoreSuffix)"
            : "Compare Mode: Base vs Bib (⌥⌘C)"
        toggleCompareItem?.state = state.isCompareModeEnabled ? .on : .off
        resetCompareItem?.isHidden = sb.rounds == 0

        let buddyKindLabel = state.dockMode == .notch ? "Bib's Notch" : "Floating Bib"
        toggleBuddyItem?.title = state.isBuddyVisible ? "Hide \(buddyKindLabel)" : "Show \(buddyKindLabel)"

        toggleNotchExpandItem?.isHidden = state.dockMode != .notch || !state.isBuddyVisible
        toggleNotchExpandItem?.title = state.notchState == .expanded
            ? "Fold Bib's Notch"
            : "Open Bib's Notch"

        dockInNotchItem?.title = state.hasHardwareNotch ? "Dock in Notch" : "Dock on Screen Edge"
        dockInNotchItem?.state = state.dockMode == .notch ? .on : .off
        floatingWindowItem?.state = state.dockMode == .floating ? .on : .off
        let activeEdge = currentNotchEdge()
        for (edge, item) in notchEdgeItems {
            item.state = (state.dockMode == .notch && edge == activeEdge) ? .on : .off
        }

        simulateNotchItem?.state = state.simulateNotch ? .on : .off
        simulateNotchItem?.isHidden = state.hasHardwareNotch

        demoBeamItem?.title = state.isDemoPreviewActive
            ? "Next Demo Beam State (\(state.beamMode.label))"
            : "Preview BorderBeam Overlay"

        if let teach = state.teachSession, !teach.isCompleted, let current = teach.currentStep {
            nextTeachStepItem?.isHidden = false
            nextTeachStepItem?.title = "Complete Step \(current.step)/\(teach.totalCount): \(current.title)"
        } else {
            nextTeachStepItem?.isHidden = true
        }

        clearBeamItem?.title = state.hasActiveAnnotations
            ? "Clear Overlay Drawings (Esc)"
            : "Clear Beam Overlay"
    }

    /// Draws a clean Clicky-inspired tilted pointer silhouette as an 18pt template icon.
    private func makePlovStatusIcon() -> NSImage {
        let size: CGFloat = 18
        let image = NSImage(size: NSSize(width: size, height: size), flipped: false) { _ in
            let triangleSize = size * 0.68
            let centerX = size * 0.50
            let centerY = size * 0.50
            let height = triangleSize * sqrt(3.0) / 2.0

            let top = CGPoint(x: centerX, y: centerY + height / 1.5)
            let bottomLeft = CGPoint(x: centerX - triangleSize / 2, y: centerY - height / 3)
            let bottomRight = CGPoint(x: centerX + triangleSize / 2, y: centerY - height / 3)

            let angle = 35.0 * .pi / 180.0
            func rotate(_ point: CGPoint) -> CGPoint {
                let dx = point.x - centerX
                let dy = point.y - centerY
                let cosA = CGFloat(cos(angle))
                let sinA = CGFloat(sin(angle))
                return CGPoint(
                    x: centerX + cosA * dx - sinA * dy,
                    y: centerY + sinA * dx + cosA * dy
                )
            }

            let path = NSBezierPath()
            path.move(to: rotate(top))
            path.line(to: rotate(bottomLeft))
            path.line(to: rotate(bottomRight))
            path.close()

            NSColor.black.setFill()
            path.fill()
            return true
        }
        image.isTemplate = true
        return image
    }

    // MARK: - Global & Local Shortcuts (⌥Space, ⌥⌘P, ⌥⌘B, ⌥⌘D, ⌥⌘H, ⌥⌘R)

    private func installHotkeyMonitors() {
        globalKeyMonitor = NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] event in
            let chars = event.charactersIgnoringModifiers?.lowercased() ?? ""
            let keyCode = event.keyCode
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let isRepeat = event.isARepeat
            Task { @MainActor [weak self] in
                self?.dispatchShortcut(
                    characters: chars,
                    keyCode: keyCode,
                    modifierRawValue: flags,
                    isRepeat: isRepeat
                )
            }
        }

        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            let chars = event.charactersIgnoringModifiers?.lowercased() ?? ""
            let keyCode = event.keyCode
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let isRepeat = event.isARepeat
            let handled = MainActor.assumeIsolated {
                self?.dispatchShortcut(
                    characters: chars,
                    keyCode: keyCode,
                    modifierRawValue: flags,
                    isRepeat: isRepeat
                ) ?? false
            }
            return handled ? nil : event
        }

        globalKeyUpMonitor = NSEvent.addGlobalMonitorForEvents(matching: .keyUp) { [weak self] event in
            let keyCode = event.keyCode
            Task { @MainActor [weak self] in
                self?.handleKeyUp(keyCode: keyCode)
            }
        }

        localKeyUpMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyUp) { [weak self] event in
            let keyCode = event.keyCode
            let handled = MainActor.assumeIsolated {
                self?.handleKeyUp(keyCode: keyCode) ?? false
            }
            return handled ? nil : event
        }

        globalFlagsMonitor = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            Task { @MainActor [weak self] in
                self?.handleFlagsChanged(modifierRawValue: flags)
            }
        }

        localFlagsMonitor = NSEvent.addLocalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            MainActor.assumeIsolated {
                self?.handleFlagsChanged(modifierRawValue: flags)
            }
            return event
        }
    }

    @discardableResult
    private func handleKeyUp(keyCode: UInt16) -> Bool {
        let pttKeyCode = settingsProvider().pushToTalkHotkey.keyCode
        guard keyCode == pttKeyCode, optionSpaceIsDown else { return false }
        optionSpaceIsDown = false
        onOptionSpaceUp()
        return true
    }

    private func handleFlagsChanged(modifierRawValue: UInt) {
        let flags = NSEvent.ModifierFlags(rawValue: modifierRawValue)
        let primary = flags.intersection([.command, .option, .control, .shift])

        let pttMods = settingsProvider().pushToTalkHotkey.modifiers
        let currentMods = BibShortcutRecorderView.extractModifiers(from: primary)
        if optionSpaceIsDown && !currentMods.isSuperset(of: pttMods) {
            optionSpaceIsDown = false
            onOptionSpaceUp()
        }

        // HeyClicky-style Spatial Lasso + Push-to-Talk chord: hold Control+Option (⌃⌥)
        // and glide cursor around any UI element while speaking.
        let isExactCtrlOption = primary == [.control, .option]
        if isExactCtrlOption && !ctrlOptionLassoIsDown && !optionSpaceIsDown {
            ctrlOptionLassoIsDown = true
            onLassoHotkeyDown()
        } else if ctrlOptionLassoIsDown && !isExactCtrlOption {
            ctrlOptionLassoIsDown = false
            onLassoHotkeyUp()
        }
    }

    @discardableResult
    private func dispatchShortcut(
        characters: String,
        keyCode: UInt16,
        modifierRawValue: UInt,
        isRepeat: Bool
    ) -> Bool {
        let primaryFlags = NSEvent.ModifierFlags(rawValue: modifierRawValue)
            .intersection([.command, .option, .control, .shift])
        let currentMods = BibShortcutRecorderView.extractModifiers(from: primaryFlags)
        let activeSettings = settingsProvider()

        // Cmd+, opens Bib Settings from anywhere when Bib is focused.
        if !isRepeat && primaryFlags == [.command] && characters == "," {
            onOpenSettings()
            return true
        }

        // Configurable Cancel / Clear Overlay hotkey (default Escape).
        if activeSettings.cancelHotkey.matches(keyCode: keyCode, modifiers: currentMods)
            && (state.hasActiveAnnotations || state.lassoSession.isVisible || state.activeComparison != nil)
            && !state.isGlassPanelOpen && state.pendingApproval == nil && state.commandAnswer == nil {
            onClearBeam()
            return true
        }

        // Configurable Push-to-Talk hotkey (default Option+Space).
        if activeSettings.pushToTalkHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            if isRepeat {
                return true
            }
            if !optionSpaceIsDown {
                optionSpaceIsDown = true
                onOptionSpaceDown()
            }
            return true
        }

        // Configurable Command HUD hotkey (default Option+Cmd+P).
        if !isRepeat && activeSettings.commandHUDHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            onAskPlovik()
            return true
        }

        // Configurable Dictation hotkey hook (default Ctrl+Option+Space).
        if !isRepeat && activeSettings.dictationHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            NotificationCenter.default.post(name: .bibDictationHotkeyTriggered, object: nil)
            return true
        }

        guard !isRepeat, primaryFlags == [.option, .command] else { return false }

        switch characters {
        case "p":
            onAskPlovik()
            return true
        case "v":
            onToggleVoiceOutput()
            return true
        case "s":
            onToggleSpicyMode()
            return true
        case "c":
            onToggleCompareMode()
            return true
        case "b":
            onToggleBuddy()
            return true
        case "n":
            onToggleNotchExpand()
            return true
        case "d":
            onCycleDemoBeam()
            return true
        case "t":
            onPreviewTeachGuide()
            return true
        case "l":
            onPreviewLassoDemo()
            return true
        case "g":
            onPreviewGlassPanel()
            return true
        case "h":
            onOpenFullHUD()
            return true
        case "r":
            onReloadBuddy()
            return true
        default:
            return false
        }
    }

    // MARK: - Menu Actions

    @objc private func handleAskPlovik() { onAskPlovik() }
    @objc private func handleTalkMicTapped() { onTalkMicTapped() }
    @objc private func handleToggleVoiceOutput() { onToggleVoiceOutput() }
    @objc private func handleToggleSpicyMode() { onToggleSpicyMode() }
    @objc private func handleToggleCompareMode() { onToggleCompareMode() }
    @objc private func handlePreviewCompare() { onPreviewCompare() }
    @objc private func handleResetCompareScoreboard() { onResetCompareScoreboard() }
    @objc private func handleToggleBuddy() { onToggleBuddy() }
    @objc private func handleSelectNotchDock() { onSelectDockMode(.notch) }
    @objc private func handleSelectFloatingWindow() { onSelectDockMode(.floating) }
    @objc private func handleToggleSimulateNotch() { onToggleSimulateNotch() }
    @objc private func handleToggleNotchExpand() { onToggleNotchExpand() }
    @objc private func handleSelectNotchEdge(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let edge = NotchEdge(rawValue: raw) else { return }
        onSelectNotchEdge(edge)
    }
    @objc private func handleCycleDemoBeam() { onCycleDemoBeam() }
    @objc private func handlePreviewTeachGuide() { onPreviewTeachGuide() }
    @objc private func handlePreviewLassoDemo() { onPreviewLassoDemo() }
    @objc private func handlePreviewGlassPanel() { onPreviewGlassPanel() }
    @objc private func handleAdvanceTeachStep() { onAdvanceTeachStep() }
    @objc private func handleClearBeam() { onClearBeam() }
    @objc private func handleOpenFullHUD() { onOpenFullHUD() }
    @objc private func handleOpenSettings() { onOpenSettings() }
    @objc private func handleReloadBuddy() { onReloadBuddy() }
    @objc private func handleResetPosition() { onResetBuddyPosition() }
    @objc private func handleQuit() { NSApplication.shared.terminate(nil) }
}
