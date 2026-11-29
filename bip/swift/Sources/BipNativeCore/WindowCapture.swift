import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision

/// Single-window ScreenCaptureKit capture used strictly for approved `escalate` turns.
/// Never captures the full desktop; downscales to `<= 1280px` PNG and redacts PII on device.
public enum WindowCapture {
    public static let maxDimensionDefault = 1280
    public static let redactionPaddingPx: CGFloat = 4.0

    private static let piiRegexes: [NSRegularExpression] = {
        let patterns = [
            // Email addresses
            #"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"#,
            // IBANs (spaced, hyphenated, or compact)
            #"\b[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){2,7}(?:[\s-]?[A-Z0-9]{1,4})?\b"#,
            // Credit card numbers (16-digit grouped/compact & 15-digit Amex)
            #"\b(?:\d{4}[\s-]?){3}\d{4}\b"#,
            #"\b\d{4}[\s-]?\d{6}[\s-]?\d{5}\b"#,
            // US SSNs
            #"\b\d{3}-\d{2}-\d{4}\b"#,
            // International phone numbers (formatted or compact +CC...)
            #"(?<!\w)\+\d{1,3}[\s.-]?(?:\(\d{1,4}\)|\d{1,4})[\s.-]?\d{3,4}(?:[\s.-]?\d{2,5}){1,2}\b"#,
            #"(?<!\w)\+\d{8,15}\b"#,
            // Local formatted phone numbers ((555) 234-5678, 555-234-5678, 030-12345678)
            #"(?<!\d)(?:\(\d{2,4}\)[\s.-]?\d{3,4}[\s.-]?\d{3,4}|\b0\d{2,4}[\s./-]\d{3,8}(?:[\s.-]\d{2,4})?|\b\d{3}[\s.-]\d{3}[\s.-]\d{4})\b"#,
            // Labeled airline/booking PNR codes
            #"(?i)\b(?:booking|pnr|confirmation|locator|record\s+locator)\s*(?:code|number|no\.?|id|ref|#)?\s*[:#-]?\s*[A-Z0-9]{5,8}\b"#,
            // Standalone 6-char uppercase alphanumeric PNR with >=2 letters and >=2 digits
            #"\b(?=[A-Z0-9]{6}\b)(?=(?:[A-Z0-9]*[A-Z]){2})(?=(?:[A-Z0-9]*\d){2})[A-Z0-9]{6}\b"#,
        ]
        return patterns.compactMap { try? NSRegularExpression(pattern: $0) }
    }()

    /// Returns true if `text` contains any detected PII pattern (email, IBAN, phone, card, SSN, PNR).
    public static func containsPII(_ text: String) -> Bool {
        guard !text.isEmpty else { return false }
        let nsRange = NSRange(text.startIndex..<text.endIndex, in: text)
        for regex in piiRegexes {
            if regex.firstMatch(in: text, range: nsRange) != nil {
                return true
            }
        }
        return false
    }

    /// Returns non-overlapping string ranges matching any PII pattern inside `text`.
    public static func piiMatchRanges(in text: String) -> [Range<String.Index>] {
        guard !text.isEmpty else { return [] }
        let nsRange = NSRange(text.startIndex..<text.endIndex, in: text)
        var rawRanges: [Range<String.Index>] = []
        for regex in piiRegexes {
            let matches = regex.matches(in: text, range: nsRange)
            for match in matches {
                if let swiftRange = Range(match.range, in: text) {
                    rawRanges.append(swiftRange)
                }
            }
        }
        guard !rawRanges.isEmpty else { return [] }

        // Sort by start index and merge overlapping ranges so duplicate pattern hits stay tight.
        let sorted = rawRanges.sorted { lhs, rhs in
            if lhs.lowerBound != rhs.lowerBound { return lhs.lowerBound < rhs.lowerBound }
            return lhs.upperBound > rhs.upperBound
        }
        var merged: [Range<String.Index>] = []
        for r in sorted {
            if let last = merged.last, r.lowerBound <= last.upperBound {
                let combinedUpper = max(last.upperBound, r.upperBound)
                merged[merged.count - 1] = last.lowerBound..<combinedUpper
            } else {
                merged.append(r)
            }
        }
        return merged
    }

    /// Converts a Vision normalized bottom-left rect `[0, 1] x [0, 1]` into top-left `CGImage` pixel coordinates.
    public static func visionNormalizedRectToCGImageRect(
        _ normalized: CGRect,
        imageWidth: Int,
        imageHeight: Int
    ) -> CGRect {
        let w = CGFloat(imageWidth)
        let h = CGFloat(imageHeight)
        let x = normalized.origin.x * w
        let y = (1.0 - normalized.maxY) * h
        let width = normalized.size.width * w
        let height = normalized.size.height * h
        let fullBounds = CGRect(x: 0, y: 0, width: w, height: h)
        return CGRect(x: x, y: y, width: width, height: height).intersection(fullBounds)
    }

    /// Runs fast on-device Apple Vision text recognition and returns PII bounding boxes
    /// in top-left `CGImage` pixel coordinates.
    public static func detectPIIBoxes(in image: CGImage) -> [CGRect] {
        guard image.width > 0, image.height > 0 else { return [] }

        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .fast
        request.usesLanguageCorrection = false

        let handler = VNImageRequestHandler(cgImage: image, orientation: .up, options: [:])
        do {
            try handler.perform([request])
        } catch {
            return []
        }

        guard let observations = request.results, !observations.isEmpty else {
            return []
        }

        var boxes: [CGRect] = []
        for observation in observations {
            guard let candidate = observation.topCandidates(1).first else { continue }
            let text = candidate.string
            let matchRanges = piiMatchRanges(in: text)
            guard !matchRanges.isEmpty else { continue }

            for range in matchRanges {
                let normRect: CGRect
                if let subBox = try? candidate.boundingBox(for: range)?.boundingBox,
                   !subBox.isEmpty {
                    normRect = subBox
                } else {
                    normRect = observation.boundingBox
                }
                let pixelRect = visionNormalizedRectToCGImageRect(
                    normRect,
                    imageWidth: image.width,
                    imageHeight: image.height
                )
                if !pixelRect.isNull && pixelRect.width >= 1 && pixelRect.height >= 1 {
                    boxes.append(pixelRect)
                }
            }
        }
        return boxes
    }

    /// Detects PII on device with Apple Vision (`.fast`) and paints opaque black redaction boxes
    /// with 4px safety padding onto a `CGContext` copy. Returns the original `CGImage` untouched when 0 boxes match.
    public static func redactPII(
        in image: CGImage
    ) -> (image: CGImage, redactedBoxes: Int, redactionMs: Double) {
        let start = CFAbsoluteTimeGetCurrent()
        let boxes = detectPIIBoxes(in: image)
        guard !boxes.isEmpty else {
            return (image, 0, elapsedMs(since: start))
        }

        let width = image.width
        let height = image.height
        let fullRect = CGRect(x: 0, y: 0, width: width, height: height)
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        let bitmapInfo = CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue

        guard let ctx = CGContext(
            data: nil,
            width: width,
            height: height,
            bitsPerComponent: 8,
            bytesPerRow: width * 4,
            space: colorSpace,
            bitmapInfo: bitmapInfo
        ) else {
            return (image, 0, elapsedMs(since: start))
        }

        ctx.draw(image, in: fullRect)
        ctx.setFillColor(CGColor(gray: 0, alpha: 1))

        for box in boxes {
            let paddedTopLeft = box.insetBy(dx: -redactionPaddingPx, dy: -redactionPaddingPx).intersection(fullRect)
            guard !paddedTopLeft.isNull && paddedTopLeft.width > 0 && paddedTopLeft.height > 0 else {
                continue
            }
            // Convert top-left CGImage pixel rect into CGContext default bottom-left user space.
            let drawRect = CGRect(
                x: floor(paddedTopLeft.minX),
                y: floor(CGFloat(height) - paddedTopLeft.maxY),
                width: ceil(paddedTopLeft.width),
                height: ceil(paddedTopLeft.height)
            ).intersection(fullRect)
            if !drawRect.isNull && drawRect.width > 0 && drawRect.height > 0 {
                ctx.fill(drawRect)
            }
        }

        let redactedImage = ctx.makeImage() ?? image
        return (redactedImage, boxes.count, elapsedMs(since: start))
    }

    /// Computes aspect-preserving scaled pixel dimensions capped at `maxDimension`.
    public static func scaledDimensions(
        width: Int,
        height: Int,
        maxDimension: Int = maxDimensionDefault
    ) -> (width: Int, height: Int) {
        guard width > 0, height > 0 else { return (1, 1) }
        let cap = max(64, min(maxDimension, maxDimensionDefault))
        let longest = max(width, height)
        guard longest > cap else {
            return (width, height)
        }
        let scale = Double(cap) / Double(longest)
        let scaledW = max(1, Int((Double(width) * scale).rounded()))
        let scaledH = max(1, Int((Double(height) * scale).rounded()))
        return (scaledW, scaledH)
    }

    /// Captures a single window as a raw `CGImage` via ScreenCaptureKit (never full desktop).
    public static func captureWindowCGImage(
        windowId: UInt32,
        maxDimension: Int = maxDimensionDefault
    ) async -> CGImage? {
        guard windowId != 0, CGPreflightScreenCaptureAccess() else {
            return nil
        }
        do {
            let shareable = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            guard let targetWindow = shareable.windows.first(where: { $0.windowID == CGWindowID(windowId) }) else {
                return nil
            }
            let filter = SCContentFilter(desktopIndependentWindow: targetWindow)
            let dims = scaledDimensions(
                width: Int(targetWindow.frame.width.rounded()),
                height: Int(targetWindow.frame.height.rounded()),
                maxDimension: maxDimension
            )
            let config = SCStreamConfiguration()
            config.width = dims.width
            config.height = dims.height
            config.showsCursor = false
            config.capturesAudio = false
            config.scalesToFit = true
            if #available(macOS 26.0, *) {
                config.captureResolution = .nominal
            }
            let image = try await SCScreenshotManager.captureImage(
                contentFilter: filter,
                configuration: config
            )
            TCCHealthChecker.recordScreenCaptureGranted()
            return image
        } catch {
            if ScreenCaptureAccessProbe.isTCCDenialError(error) {
                TCCHealthChecker.recordScreenCaptureDenied()
            }
            return nil
        }
    }

    /// Captures ONLY the target window ID via `SCContentFilter(desktopIndependentWindow:)`,
    /// redacting on-device PII with Apple Vision before PNG encoding.
    public static func captureWindow(
        windowId: UInt32,
        maxDimension: Int = maxDimensionDefault,
        includeBase64: Bool = true,
        outputPath: String? = nil
    ) async -> WindowCaptureResult {
        let start = CFAbsoluteTimeGetCurrent()

        guard windowId != 0 else {
            return WindowCaptureResult(
                ok: false,
                windowId: 0,
                appName: "",
                windowTitle: "",
                width: 0,
                height: 0,
                pngBase64: nil,
                path: nil,
                ms: elapsedMs(since: start),
                error: "window_id_required_never_full_desktop"
            )
        }

        guard CGPreflightScreenCaptureAccess() else {
            return WindowCaptureResult(
                ok: false,
                windowId: windowId,
                appName: "",
                windowTitle: "",
                width: 0,
                height: 0,
                pngBase64: nil,
                path: nil,
                ms: elapsedMs(since: start),
                error: "screen_recording_permission_missing"
            )
        }

        do {
            let shareable = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            guard let targetWindow = shareable.windows.first(where: { $0.windowID == CGWindowID(windowId) }) else {
                return WindowCaptureResult(
                    ok: false,
                    windowId: windowId,
                    appName: "",
                    windowTitle: "",
                    width: 0,
                    height: 0,
                    pngBase64: nil,
                    path: nil,
                    ms: elapsedMs(since: start),
                    error: "window_not_found"
                )
            }

            let filter = SCContentFilter(desktopIndependentWindow: targetWindow)
            let dims = scaledDimensions(
                width: Int(targetWindow.frame.width.rounded()),
                height: Int(targetWindow.frame.height.rounded()),
                maxDimension: maxDimension
            )

            let config = SCStreamConfiguration()
            config.width = dims.width
            config.height = dims.height
            config.showsCursor = false
            config.capturesAudio = false
            config.scalesToFit = true

            if #available(macOS 26.0, *) {
                config.captureResolution = .nominal
            }

            let capturedImage = try await SCScreenshotManager.captureImage(
                contentFilter: filter,
                configuration: config
            )
            TCCHealthChecker.recordScreenCaptureGranted()
            let redaction = redactPII(in: capturedImage)
            let finalImage = redaction.image

            guard let pngData = encodePNG(finalImage) else {
                return WindowCaptureResult(
                    ok: false,
                    windowId: windowId,
                    appName: targetWindow.owningApplication?.applicationName ?? "",
                    windowTitle: targetWindow.title ?? "",
                    width: finalImage.width,
                    height: finalImage.height,
                    pngBase64: nil,
                    path: nil,
                    ms: elapsedMs(since: start),
                    redactedPiiBoxes: redaction.redactedBoxes,
                    redactionMs: redaction.redactionMs,
                    error: "png_encoding_failed"
                )
            }

            var savedPath: String? = nil
            if let explicitPath = outputPath, let safeURL = PathValidator.validateHomePath(explicitPath) {
                try FileManager.default.createDirectory(
                    at: safeURL.deletingLastPathComponent(),
                    withIntermediateDirectories: true,
                    attributes: [.posixPermissions: 0o700]
                )
                try pngData.write(to: safeURL, options: .atomic)
                savedPath = safeURL.path
            }

            return WindowCaptureResult(
                ok: true,
                windowId: windowId,
                appName: targetWindow.owningApplication?.applicationName ?? "",
                windowTitle: targetWindow.title ?? "",
                width: finalImage.width,
                height: finalImage.height,
                pngBase64: includeBase64 ? pngData.base64EncodedString() : nil,
                path: savedPath,
                ms: elapsedMs(since: start),
                redactedPiiBoxes: redaction.redactedBoxes,
                redactionMs: redaction.redactionMs
            )
        } catch {
            if ScreenCaptureAccessProbe.isTCCDenialError(error) {
                TCCHealthChecker.recordScreenCaptureDenied()
            }
            return WindowCaptureResult(
                ok: false,
                windowId: windowId,
                appName: "",
                windowTitle: "",
                width: 0,
                height: 0,
                pngBase64: nil,
                path: nil,
                ms: elapsedMs(since: start),
                error: error.localizedDescription
            )
        }
    }

    public static func encodePNG(_ image: CGImage) -> Data? {
        let data = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil) else {
            return nil
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            return nil
        }
        return data as Data
    }

    private static func elapsedMs(since start: CFAbsoluteTime) -> Double {
        ((CFAbsoluteTimeGetCurrent() - start) * 1000.0).rounded(toPlaces: 2)
    }
}
