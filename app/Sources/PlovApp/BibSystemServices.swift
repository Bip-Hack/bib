import CoreAudio
import Foundation
import Network
import Observation
import os
import PlovCore
import ServiceManagement

// MARK: - Clean Integration Hooks for Other Workers (Notch, Glass Panel, Dictation)

extension Notification.Name {
    /// Post to open Bib Settings from any surface (notch, glass panel, menu bar).
    /// Optional `userInfo["tab"]`: `BibSettingsTab.rawValue`.
    static let bibOpenSettings = Notification.Name("dev.plov.bib.openSettings")
    /// Posted whenever `BibSettings` changes so independent surfaces can stay in sync.
    static let bibSettingsDidChange = Notification.Name("dev.plov.bib.settingsDidChange")
    /// Posted when the configurable Dictation hotkey is triggered (hook for the dictation worker).
    static let bibDictationHotkeyTriggered = Notification.Name("dev.plov.bib.dictationHotkeyTriggered")
}

// MARK: - Live Network Monitor (Wi-Fi Offline / Online Handoff)

/// Observes live macOS network reachability (`NWPathMonitor`) so Bib immediately detects
/// Wi-Fi off -> local fallback and Wi-Fi on -> automatic Cloud Brain resume.
@MainActor
@Observable
final class BibNetworkMonitor {
    private(set) var isOnline: Bool = true
    private(set) var interfaceLabel: String = "Online"

    var onConnectivityChanged: (@MainActor (Bool, String) -> Void)?

    private var monitor: NWPathMonitor?
    private let queue = DispatchQueue(label: "dev.plov.bib.network-monitor", qos: .utility)

    func start() {
        guard monitor == nil else { return }
        let pathMonitor = NWPathMonitor()
        pathMonitor.pathUpdateHandler = { [weak self] path in
            let online = path.status == .satisfied
            let label: String
            if !online {
                label = "Offline"
            } else if path.usesInterfaceType(.wifi) {
                label = "Wi-Fi"
            } else if path.usesInterfaceType(.wiredEthernet) {
                label = "Ethernet"
            } else if path.usesInterfaceType(.cellular) {
                label = "Cellular"
            } else {
                label = "Online"
            }
            Task { @MainActor [weak self] in
                guard let self else { return }
                let changed = self.isOnline != online
                self.isOnline = online
                self.interfaceLabel = label
                if changed {
                    self.onConnectivityChanged?(online, label)
                }
            }
        }
        pathMonitor.start(queue: queue)
        self.monitor = pathMonitor
    }

    func stop() {
        monitor?.cancel()
        monitor = nil
    }
}

// MARK: - CoreAudio Device Discovery (Microphone & Output Pickers)

struct BibAudioDeviceInfo: Identifiable, Hashable, Sendable {
    let uid: String
    let name: String
    let deviceID: AudioDeviceID
    let isDefault: Bool

    var id: String { uid }
}

@MainActor
@Observable
final class BibAudioDeviceManager {
    private(set) var inputDevices: [BibAudioDeviceInfo] = []
    private(set) var outputDevices: [BibAudioDeviceInfo] = []

    init() {
        refresh()
    }

    func refresh() {
        inputDevices = Self.enumerateDevices(scope: kAudioDevicePropertyScopeInput)
        outputDevices = Self.enumerateDevices(scope: kAudioDevicePropertyScopeOutput)
    }

    /// Resolves a CoreAudio `AudioDeviceID` for the user's selected device UID (nil for System Default).
    func audioDeviceID(forUID uid: String, isInput: Bool) -> AudioDeviceID? {
        guard uid != "system_default" else { return nil }
        let list = isInput ? inputDevices : outputDevices
        return list.first(where: { $0.uid == uid })?.deviceID
    }

    /// Optionally mutes or restores the macOS default output device while the user is recording.
    static func setSystemOutputMuted(_ muted: Bool) -> Bool? {
        guard let deviceID = defaultDeviceID(selector: kAudioHardwarePropertyDefaultOutputDevice) else {
            return nil
        }
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyMute,
            mScope: kAudioDevicePropertyScopeOutput,
            mElement: kAudioObjectPropertyElementMain
        )
        guard AudioObjectHasProperty(deviceID, &address) else { return nil }

        var previousMute: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        guard AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &previousMute) == noErr else {
            return nil
        }

        var nextMute: UInt32 = muted ? 1 : 0
        let status = AudioObjectSetPropertyData(deviceID, &address, 0, nil, size, &nextMute)
        return status == noErr ? (previousMute != 0) : nil
    }

    private static func defaultDeviceID(selector: AudioObjectPropertySelector) -> AudioDeviceID? {
        var address = AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var deviceID = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        let status = AudioObjectGetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            0,
            nil,
            &size,
            &deviceID
        )
        return status == noErr && deviceID != 0 ? deviceID : nil
    }

    private static func enumerateDevices(scope: AudioObjectPropertyScope) -> [BibAudioDeviceInfo] {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDevices,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var dataSize: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            0,
            nil,
            &dataSize
        ) == noErr, dataSize > 0 else {
            return []
        }

        let count = Int(dataSize) / MemoryLayout<AudioDeviceID>.size
        var deviceIDs = [AudioDeviceID](repeating: 0, count: count)
        guard AudioObjectGetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            0,
            nil,
            &dataSize,
            &deviceIDs
        ) == noErr else {
            return []
        }

        let defaultSelector: AudioObjectPropertySelector = scope == kAudioDevicePropertyScopeInput
            ? kAudioHardwarePropertyDefaultInputDevice
            : kAudioHardwarePropertyDefaultOutputDevice
        let defaultID = defaultDeviceID(selector: defaultSelector)

        var results: [BibAudioDeviceInfo] = []
        for id in deviceIDs {
            guard hasChannels(deviceID: id, scope: scope),
                  let uid = stringProperty(deviceID: id, selector: kAudioDevicePropertyDeviceUID),
                  let name = stringProperty(deviceID: id, selector: kAudioObjectPropertyName),
                  !uid.isEmpty,
                  !name.isEmpty else {
                continue
            }
            results.append(BibAudioDeviceInfo(uid: uid, name: name, deviceID: id, isDefault: id == defaultID))
        }
        return results.sorted { lhs, rhs in
            if lhs.isDefault != rhs.isDefault { return lhs.isDefault }
            return lhs.name.localizedCaseInsensitiveCompare(rhs.name) == .orderedAscending
        }
    }

    private static func hasChannels(deviceID: AudioDeviceID, scope: AudioObjectPropertyScope) -> Bool {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyStreamConfiguration,
            mScope: scope,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(deviceID, &address, 0, nil, &size) == noErr,
              size >= UInt32(MemoryLayout<AudioBufferList>.size) else {
            return false
        }
        let rawBuffer = UnsafeMutableRawPointer.allocate(
            byteCount: Int(size),
            alignment: MemoryLayout<AudioBufferList>.alignment
        )
        defer { rawBuffer.deallocate() }
        guard AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, rawBuffer) == noErr else {
            return false
        }
        let bufferList = rawBuffer.assumingMemoryBound(to: AudioBufferList.self)
        let buffers = UnsafeMutableAudioBufferListPointer(bufferList)
        return buffers.contains { $0.mNumberChannels > 0 }
    }

    private static func stringProperty(
        deviceID: AudioDeviceID,
        selector: AudioObjectPropertySelector
    ) -> String? {
        var address = AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        let status = AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &value)
        guard status == noErr, let cfString = value?.takeRetainedValue() else { return nil }
        return cfString as String
    }
}

// MARK: - Launch at Login (SMAppService)

enum BibLaunchAtLoginManager {
    private static let logger = Logger(subsystem: "dev.plov.app", category: "LaunchAtLogin")

    static var isAvailableInCurrentBundle: Bool {
        Bundle.main.bundleURL.pathExtension == "app"
    }

    static var isEnabled: Bool {
        guard isAvailableInCurrentBundle else { return false }
        return SMAppService.mainApp.status == .enabled
    }

    /// Registers or unregisters Bib as a macOS login item. Returns nil on success or a friendly hint.
    @discardableResult
    static func setEnabled(_ enabled: Bool) -> String? {
        guard isAvailableInCurrentBundle else {
            return "Launch at Login activates when running as the signed BIP app."
        }
        do {
            if enabled {
                try SMAppService.mainApp.register()
            } else {
                try SMAppService.mainApp.unregister()
            }
            return nil
        } catch {
            logger.debug("SMAppService toggle failed: \(error.localizedDescription, privacy: .public)")
            return "Could not update macOS Login Items (\(error.localizedDescription))."
        }
    }
}
