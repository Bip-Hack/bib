import AppKit
import PlovCore

/// Menu bar `NSStatusItem` + global/local hotkey controller modeled cleanly after
/// Clicky's menu bar architecture (MIT).
@MainActor
final class MenuBarController: NSObject, NSMenuDelegate {
    private let state: PlovAppState
    private let onAskPlovik: @MainActor () -> Void
    private let onToggleVoiceOutput: @MainActor () -> Void
    private let onToggleSpicyMode: @MainActor () -> Void
    private let onToggleBuddy: @MainActor () -> Void
    private let onSelectDockMode: @MainActor (NotchDockMode) -> Void
    private let onToggleSimulateNotch: @MainActor () -> Void
    private let onToggleNotchExpand: @MainActor () -> Void
    private let onCycleDemoBeam: @MainActor () -> Void
    private let onPreviewTeachGuide: @MainActor () -> Void
    private let onAdvanceTeachStep: @MainActor () -> Void
    private let onClearBeam: @MainActor () -> Void
    private let onOpenFullHUD: @MainActor () -> Void
    private let onReloadBuddy: @MainActor () -> Void
    private let onResetBuddyPosition: @MainActor () -> Void

    private var statusItem: NSStatusItem?
    private let menu = NSMenu()
    private var statusSummaryItem: NSMenuItem?
    private var toggleVoiceItem: NSMenuItem?
    private var toggleSpicyItem: NSMenuItem?
    private var toggleBuddyItem: NSMenuItem?
    private var toggleNotchExpandItem: NSMenuItem?
    private var dockInNotchItem: NSMenuItem?
    private var floatingWindowItem: NSMenuItem?
    private var simulateNotchItem: NSMenuItem?
    private var demoBeamItem: NSMenuItem?
    private var nextTeachStepItem: NSMenuItem?
    private var clearBeamItem: NSMenuItem?

    private var globalKeyMonitor: Any?
    private var localKeyMonitor: Any?

    init(
        state: PlovAppState,
        onAskPlovik: @escaping @MainActor () -> Void,
        onToggleVoiceOutput: @escaping @MainActor () -> Void,
        onToggleSpicyMode: @escaping @MainActor () -> Void = {},
        onToggleBuddy: @escaping @MainActor () -> Void,
        onSelectDockMode: @escaping @MainActor (NotchDockMode) -> Void,
        onToggleSimulateNotch: @escaping @MainActor () -> Void,
        onToggleNotchExpand: @escaping @MainActor () -> Void,
        onCycleDemoBeam: @escaping @MainActor () -> Void,
        onPreviewTeachGuide: @escaping @MainActor () -> Void,
        onAdvanceTeachStep: @escaping @MainActor () -> Void,
        onClearBeam: @escaping @MainActor () -> Void,
        onOpenFullHUD: @escaping @MainActor () -> Void,
        onReloadBuddy: @escaping @MainActor () -> Void,
        onResetBuddyPosition: @escaping @MainActor () -> Void
    ) {
        self.state = state
        self.onAskPlovik = onAskPlovik
        self.onToggleVoiceOutput = onToggleVoiceOutput
        self.onToggleSpicyMode = onToggleSpicyMode
        self.onToggleBuddy = onToggleBuddy
        self.onSelectDockMode = onSelectDockMode
        self.onToggleSimulateNotch = onToggleSimulateNotch
        self.onToggleNotchExpand = onToggleNotchExpand
        self.onCycleDemoBeam = onCycleDemoBeam
        self.onPreviewTeachGuide = onPreviewTeachGuide
        self.onAdvanceTeachStep = onAdvanceTeachStep
        self.onClearBeam = onClearBeam
        self.onOpenFullHUD = onOpenFullHUD
        self.onReloadBuddy = onReloadBuddy
        self.onResetBuddyPosition = onResetBuddyPosition
        super.init()
    }

    func start() {
        createStatusItem()
        installHotkeyMonitors()
    }

    func stop() {
        if let globalKeyMonitor {
            NSEvent.removeMonitor(globalKeyMonitor)
            self.globalKeyMonitor = nil
        }
        if let localKeyMonitor {
            NSEvent.removeMonitor(localKeyMonitor)
            self.localKeyMonitor = nil
        }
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
            button.toolTip = "Plov Local AI Buddy"
        }

        menu.delegate = self
        buildMenuItems()
        item.menu = menu
        statusItem = item
    }

    private func buildMenuItems() {
        menu.removeAllItems()

        let summary = NSMenuItem(title: "Plov · Starting...", action: nil, keyEquivalent: "")
        summary.isEnabled = false
        menu.addItem(summary)
        statusSummaryItem = summary

        menu.addItem(.separator())

        let askPlovik = NSMenuItem(
            title: "Ask Plovik... (⌥Space / ⌥⌘P)",
            action: #selector(handleAskPlovik),
            keyEquivalent: "p"
        )
        askPlovik.keyEquivalentModifierMask = [.option, .command]
        askPlovik.target = self
        menu.addItem(askPlovik)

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
            title: "Expand Notch Buddy",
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
            title: "Quit Plov",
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
        statusSummaryItem?.title = "\(state.connectionState.rawValue) · \(state.activeModelTier) · \(tonePart) · \(voicePart)\(latencyPart)"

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

        let buddyKindLabel = state.dockMode == .notch ? "Notch Buddy" : "Floating Buddy"
        toggleBuddyItem?.title = state.isBuddyVisible ? "Hide \(buddyKindLabel)" : "Show \(buddyKindLabel)"

        toggleNotchExpandItem?.isHidden = state.dockMode != .notch || !state.isBuddyVisible
        toggleNotchExpandItem?.title = state.notchState == .expanded
            ? "Collapse Notch Buddy"
            : "Expand Notch Buddy"

        let notchSubtitle: String = switch state.notchGeometry.kind {
        case .hardware: "Dock in Notch"
        case .simulated: "Dock in Notch (Simulated)"
        case .topEdgePill: "Dock in Notch (Top Pill)"
        }
        dockInNotchItem?.title = notchSubtitle
        dockInNotchItem?.state = state.dockMode == .notch ? .on : .off
        floatingWindowItem?.state = state.dockMode == .floating ? .on : .off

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
            Task { @MainActor [weak self] in
                self?.dispatchShortcut(characters: chars, keyCode: keyCode, modifierRawValue: flags)
            }
        }

        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            let chars = event.charactersIgnoringModifiers?.lowercased() ?? ""
            let keyCode = event.keyCode
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let handled = MainActor.assumeIsolated {
                self?.dispatchShortcut(characters: chars, keyCode: keyCode, modifierRawValue: flags) ?? false
            }
            return handled ? nil : event
        }
    }

    @discardableResult
    private func dispatchShortcut(characters: String, keyCode: UInt16, modifierRawValue: UInt) -> Bool {
        let primaryFlags = NSEvent.ModifierFlags(rawValue: modifierRawValue)
            .intersection([.command, .option, .control, .shift])

        // Escape key (keyCode 53) clears active screen drawings/teach annotations cleanly.
        if keyCode == 53 && primaryFlags.isEmpty && state.hasActiveAnnotations
            && !state.isCommandHUDOpen && state.pendingApproval == nil && state.commandAnswer == nil {
            onClearBeam()
            return true
        }

        // Primary summon hotkey: Option+Space (keyCode 49), resilient to Caps Lock / Fn flags.
        if primaryFlags == [.option] && (keyCode == 49 || characters == " ") {
            onAskPlovik()
            return true
        }

        guard primaryFlags == [.option, .command] else { return false }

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
    @objc private func handleToggleVoiceOutput() { onToggleVoiceOutput() }
    @objc private func handleToggleSpicyMode() { onToggleSpicyMode() }
    @objc private func handleToggleBuddy() { onToggleBuddy() }
    @objc private func handleSelectNotchDock() { onSelectDockMode(.notch) }
    @objc private func handleSelectFloatingWindow() { onSelectDockMode(.floating) }
    @objc private func handleToggleSimulateNotch() { onToggleSimulateNotch() }
    @objc private func handleToggleNotchExpand() { onToggleNotchExpand() }
    @objc private func handleCycleDemoBeam() { onCycleDemoBeam() }
    @objc private func handlePreviewTeachGuide() { onPreviewTeachGuide() }
    @objc private func handleAdvanceTeachStep() { onAdvanceTeachStep() }
    @objc private func handleClearBeam() { onClearBeam() }
    @objc private func handleOpenFullHUD() { onOpenFullHUD() }
    @objc private func handleReloadBuddy() { onReloadBuddy() }
    @objc private func handleResetPosition() { onResetBuddyPosition() }
    @objc private func handleQuit() { NSApplication.shared.terminate(nil) }
}
