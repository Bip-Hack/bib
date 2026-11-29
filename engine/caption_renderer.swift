// plov-caption: Native macOS CoreGraphics/CoreText renderer for animated word-by-word reel captions.
// Compiled on demand by engine/make_reel.py via `swiftc -O` into engine/bin/plov-caption.
// Renders Acuity Clips / modern short-form style transparent PNG overlays with thick dark strokes,
// soft drop shadows, rounded active-word highlights, spring pop scaling, and strict safe-zone margins.

import CoreGraphics
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct WordItem: Decodable {
    let text: String
    let active: Bool
    let keyword: Bool?
}

struct FrameSpec: Decodable {
    let file: String
    let scale: Double?
    let words: [WordItem]
}

struct RenderSpec: Decodable {
    let width: Int
    let height: Int
    let font_size: Double
    let safe_margin_x: Double?
    let highlight_hex: String?
    let accent_hex: String?
    let pill_hex: String?
    let out_dir: String
    let frames: [FrameSpec]
}

struct RGBA {
    let r: CGFloat
    let g: CGFloat
    let b: CGFloat
    let a: CGFloat
}

func parseHex(_ hex: String?, fallback: RGBA) -> RGBA {
    guard var s = hex?.trimmingCharacters(in: .whitespacesAndNewlines), !s.isEmpty else {
        return fallback
    }
    if s.hasPrefix("#") { s.removeFirst() }
    guard s.count == 6 || s.count == 8, let val = UInt64(s, radix: 16) else {
        return fallback
    }
    if s.count == 6 {
        return RGBA(
            r: CGFloat((val >> 16) & 0xFF) / 255.0,
            g: CGFloat((val >> 8) & 0xFF) / 255.0,
            b: CGFloat(val & 0xFF) / 255.0,
            a: 1.0
        )
    } else {
        return RGBA(
            r: CGFloat((val >> 24) & 0xFF) / 255.0,
            g: CGFloat((val >> 16) & 0xFF) / 255.0,
            b: CGFloat((val >> 8) & 0xFF) / 255.0,
            a: CGFloat(val & 0xFF) / 255.0
        )
    }
}

func makeCGColor(_ c: RGBA, space: CGColorSpace) -> CGColor {
    CGColor(colorSpace: space, components: [c.r, c.g, c.b, c.a])!
}

func loadDisplayFont(size: CGFloat) -> CTFont {
    let candidates = [
        "HelveticaNeue-CondensedBlack",
        "Impact",
        "AvenirNextCondensed-Heavy",
        "HelveticaNeue-Bold",
    ]
    for name in candidates {
        let font = CTFontCreateWithName(name as CFString, size, nil)
        let actual = CTFontCopyPostScriptName(font) as String
        if actual.lowercased().contains(name.lowercased().split(separator: "-").first ?? "") {
            return font
        }
    }
    return CTFontCreateUIFontForLanguage(.system, size, nil)
        ?? CTFontCreateWithName("Helvetica-Bold" as CFString, size, nil)
}

func writePNG(_ image: CGImage, to url: URL) throws {
    guard let dest = CGImageDestinationCreateWithURL(
        url as CFURL,
        UTType.png.identifier as CFString,
        1,
        nil
    ) else {
        throw NSError(domain: "plov-caption", code: 2, userInfo: [NSLocalizedDescriptionKey: "Cannot create PNG destination"])
    }
    CGImageDestinationAddImage(dest, image, nil)
    if !CGImageDestinationFinalize(dest) {
        throw NSError(domain: "plov-caption", code: 3, userInfo: [NSLocalizedDescriptionKey: "Failed to finalize PNG"])
    }
}

func measureWord(_ text: String, font: CTFont) -> (width: CGFloat, ascent: CGFloat, descent: CGFloat) {
    let attrs: [NSAttributedString.Key: Any] = [
        NSAttributedString.Key(kCTFontAttributeName as String): font,
    ]
    let attrStr = NSAttributedString(string: text, attributes: attrs)
    let line = CTLineCreateWithAttributedString(attrStr)
    var ascent: CGFloat = 0
    var descent: CGFloat = 0
    var leading: CGFloat = 0
    let w = CGFloat(CTLineGetTypographicBounds(line, &ascent, &descent, &leading))
    return (w, ascent, descent)
}

func drawWordText(
    ctx: CGContext,
    text: String,
    font: CTFont,
    origin: CGPoint,
    fillColor: CGColor,
    strokeColor: CGColor,
    strokeWidthPct: CGFloat
) {
    // 1. Thick outer dark stroke with soft drop shadow
    ctx.saveGState()
    ctx.setShadow(
        offset: CGSize(width: 0, height: -4),
        blur: 10,
        color: CGColor(red: 0, green: 0, blue: 0, alpha: 0.72)
    )
    let strokeAttrs: [NSAttributedString.Key: Any] = [
        NSAttributedString.Key(kCTFontAttributeName as String): font,
        NSAttributedString.Key(kCTStrokeColorAttributeName as String): strokeColor,
        NSAttributedString.Key(kCTStrokeWidthAttributeName as String): strokeWidthPct,
        NSAttributedString.Key(kCTForegroundColorAttributeName as String): fillColor,
    ]
    let strokeLine = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: strokeAttrs))
    ctx.textMatrix = .identity
    ctx.textPosition = origin
    CTLineDraw(strokeLine, ctx)
    ctx.restoreGState()

    // 2. Crisp solid fill pass on top so inner glyphs stay razor sharp
    ctx.saveGState()
    let fillAttrs: [NSAttributedString.Key: Any] = [
        NSAttributedString.Key(kCTFontAttributeName as String): font,
        NSAttributedString.Key(kCTForegroundColorAttributeName as String): fillColor,
    ]
    let fillLine = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: fillAttrs))
    ctx.textMatrix = .identity
    ctx.textPosition = origin
    CTLineDraw(fillLine, ctx)
    ctx.restoreGState()
}

func renderFrame(
    spec: RenderSpec,
    frame: FrameSpec,
    outDir: URL,
    highlightRGBA: RGBA,
    accentRGBA: RGBA,
    pillRGBA: RGBA
) throws {
    let width = spec.width
    let height = spec.height
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    let bitmapInfo = CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue)
    guard let ctx = CGContext(
        data: nil,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: width * 4,
        space: colorSpace,
        bitmapInfo: bitmapInfo.rawValue
    ) else {
        throw NSError(domain: "plov-caption", code: 1, userInfo: [NSLocalizedDescriptionKey: "Failed to allocate CGContext"])
    }

    ctx.clear(CGRect(x: 0, y: 0, width: width, height: height))
    ctx.setAllowsAntialiasing(true)
    ctx.setShouldAntialias(true)
    ctx.setAllowsFontSmoothing(true)
    ctx.setShouldSmoothFonts(true)

    let outURL = outDir.appendingPathComponent(frame.file)
    if frame.words.isEmpty {
        guard let img = ctx.makeImage() else { return }
        try writePNG(img, to: outURL)
        return
    }

    let safeMarginX = CGFloat(spec.safe_margin_x ?? Double(width) * 0.095)
    let maxLineWidth = max(200.0, CGFloat(width) - safeMarginX * 2.0)

    // Auto-scale base font size down slightly if the chunk is wide so safe zones are never violated
    var baseSize = CGFloat(spec.font_size)
    let wordsUpper = frame.words.map { $0.text.uppercased() }

    func layoutMetrics(size: CGFloat) -> (font: CTFont, widths: [CGFloat], spaceW: CGFloat, totalW: CGFloat, ascent: CGFloat, descent: CGFloat) {
        let font = loadDisplayFont(size: size)
        let spaceW = size * 0.36
        var widths: [CGFloat] = []
        var maxAscent: CGFloat = 0
        var maxDescent: CGFloat = 0
        for w in wordsUpper {
            let m = measureWord(w, font: font)
            widths.append(m.width)
            maxAscent = max(maxAscent, m.ascent)
            maxDescent = max(maxDescent, m.descent)
        }
        let total = widths.reduce(0, +) + spaceW * CGFloat(max(0, widths.count - 1))
        return (font, widths, spaceW, total, maxAscent, maxDescent)
    }

    var metrics = layoutMetrics(size: baseSize)
    while metrics.totalW > maxLineWidth && baseSize > 30 {
        baseSize *= 0.92
        metrics = layoutMetrics(size: baseSize)
    }

    let whiteColor = makeCGColor(RGBA(r: 1, g: 1, b: 1, a: 1), space: colorSpace)
    let strokeColor = makeCGColor(RGBA(r: 0.04, g: 0.04, b: 0.07, a: 0.96), space: colorSpace)
    let highlightColor = makeCGColor(highlightRGBA, space: colorSpace)
    let accentColor = makeCGColor(accentRGBA, space: colorSpace)
    let pillColor = makeCGColor(pillRGBA, space: colorSpace)

    let activeScale = CGFloat(frame.scale ?? 1.08)
    let baselineY = (CGFloat(height) - (metrics.ascent + metrics.descent)) * 0.5 + metrics.descent
    let startX = (CGFloat(width) - metrics.totalW) * 0.5

    // Pass 1: draw subtle dark pill behind active word first so it never covers neighboring letters
    var pass1X = startX
    for (idx, word) in frame.words.enumerated() {
        let wordW = metrics.widths[idx]
        if word.active {
            let centerX = pass1X + wordW * 0.5
            let centerY = baselineY + (metrics.ascent - metrics.descent) * 0.35
            let padX = baseSize * 0.14
            let padY = baseSize * 0.11
            let pillRect = CGRect(
                x: pass1X - padX,
                y: baselineY - metrics.descent - padY * 0.65,
                width: wordW + padX * 2.0,
                height: metrics.ascent + metrics.descent + padY * 1.4
            )
            let pillPath = CGPath(
                roundedRect: pillRect,
                cornerWidth: baseSize * 0.22,
                cornerHeight: baseSize * 0.22,
                transform: nil
            )
            ctx.saveGState()
            ctx.translateBy(x: centerX, y: centerY)
            ctx.scaleBy(x: activeScale, y: activeScale)
            ctx.translateBy(x: -centerX, y: -centerY)
            ctx.setShadow(
                offset: CGSize(width: 0, height: -4),
                blur: 14,
                color: CGColor(red: 0, green: 0, blue: 0, alpha: 0.55)
            )
            ctx.addPath(pillPath)
            ctx.setFillColor(pillColor)
            ctx.fillPath()
            ctx.restoreGState()
        }
        pass1X += wordW + metrics.spaceW
    }

    // Pass 2: draw all words (active word pops slightly on top)
    var cursorX = startX
    for (idx, word) in frame.words.enumerated() {
        let text = wordsUpper[idx]
        let wordW = metrics.widths[idx]
        let isKeyword = word.keyword ?? false

        if word.active {
            let centerX = cursorX + wordW * 0.5
            let centerY = baselineY + (metrics.ascent - metrics.descent) * 0.35
            ctx.saveGState()
            ctx.translateBy(x: centerX, y: centerY)
            ctx.scaleBy(x: activeScale, y: activeScale)
            ctx.translateBy(x: -centerX, y: -centerY)
            let activeFill = isKeyword ? accentColor : highlightColor
            drawWordText(
                ctx: ctx,
                text: text,
                font: metrics.font,
                origin: CGPoint(x: cursorX, y: baselineY),
                fillColor: activeFill,
                strokeColor: strokeColor,
                strokeWidthPct: 14.0
            )
            ctx.restoreGState()
        } else {
            drawWordText(
                ctx: ctx,
                text: text,
                font: metrics.font,
                origin: CGPoint(x: cursorX, y: baselineY),
                fillColor: whiteColor,
                strokeColor: strokeColor,
                strokeWidthPct: 14.0
            )
        }

        cursorX += wordW + metrics.spaceW
    }

    guard let img = ctx.makeImage() else { return }
    try writePNG(img, to: outURL)
}

func run() -> Int32 {
    var specPath: String? = nil
    var idx = 1
    while idx < CommandLine.arguments.count {
        let arg = CommandLine.arguments[idx]
        if arg == "--spec", idx + 1 < CommandLine.arguments.count {
            specPath = CommandLine.arguments[idx + 1]
            idx += 2
        } else {
            idx += 1
        }
    }

    let data: Data
    do {
        if let p = specPath {
            data = try Data(contentsOf: URL(fileURLWithPath: p))
        } else {
            data = FileHandle.standardInput.readDataToEndOfFile()
        }
        let spec = try JSONDecoder().decode(RenderSpec.self, from: data)
        let outDir = URL(fileURLWithPath: spec.out_dir, isDirectory: true)
        try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)

        let highlightRGBA = parseHex(spec.highlight_hex, fallback: RGBA(r: 1.0, g: 0.90, b: 0.0, a: 1.0))
        let accentRGBA = parseHex(spec.accent_hex, fallback: RGBA(r: 0.0, g: 0.94, b: 1.0, a: 1.0))
        let pillRGBA = parseHex(spec.pill_hex, fallback: RGBA(r: 0.05, g: 0.05, b: 0.10, a: 0.78))

        let errorLock = NSLock()
        var firstError: Error? = nil

        DispatchQueue.concurrentPerform(iterations: spec.frames.count) { i in
            errorLock.lock()
            let aborted = firstError != nil
            errorLock.unlock()
            if aborted { return }
            do {
                try renderFrame(
                    spec: spec,
                    frame: spec.frames[i],
                    outDir: outDir,
                    highlightRGBA: highlightRGBA,
                    accentRGBA: accentRGBA,
                    pillRGBA: pillRGBA
                )
            } catch {
                errorLock.lock()
                if firstError == nil { firstError = error }
                errorLock.unlock()
            }
        }

        if let err = firstError {
            fputs("plov-caption error: \(err.localizedDescription)\n", stderr)
            return 1
        }
        let summary = "{\"ok\":true,\"frames\":\(spec.frames.count)}\n"
        if let out = summary.data(using: .utf8) {
            FileHandle.standardOutput.write(out)
        }
        return 0
    } catch {
        fputs("plov-caption error: \(error.localizedDescription)\n", stderr)
        return 1
    }
}

exit(run())
