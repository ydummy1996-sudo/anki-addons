import Foundation
import CoreGraphics
import ImageIO
import PDFKit
import Vision

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

let args = CommandLine.arguments
guard args.count >= 3 else { fail("usage: pdfkit_render info|render input [page output maxDimension]") }
if args[1] == "ocr" {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.recognitionLanguages = ["ko-KR","en-US"]
    do {
        try VNImageRequestHandler(url: URL(fileURLWithPath: args[2]), options: [:]).perform([request])
        print((request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n"))
        exit(0)
    } catch { fail("Vision OCR: \(error)") }
}
if args[1] == "text" {
    guard args.count == 8, let number = Int(args[3]),
          let x = Double(args[4]), let y = Double(args[5]), let w = Double(args[6]), let h = Double(args[7]),
          let pdf = PDFDocument(url: URL(fileURLWithPath: args[2])),
          let page = pdf.page(at: number-1) else { fail("Invalid text selection") }
    let box = page.bounds(for: .cropBox)
    let region = CGRect(x: box.minX + x * box.width, y: box.minY + (1-y-h) * box.height,
                        width: w * box.width, height: h * box.height)
    print(page.selection(for: region)?.string ?? "")
    exit(0)
}
guard let document = CGPDFDocument(URL(fileURLWithPath: args[2]) as CFURL) else { fail("Cannot open PDF") }
guard document.isUnlocked else { fail("PDF is encrypted or password protected") }
if args[1] == "info" {
    print(document.numberOfPages)
    exit(0)
}
if args[1] == "sizes" {
    for index in 1...document.numberOfPages {
        guard let page = document.page(at:index) else { fail("Invalid page") }
        let box = page.getBoxRect(.cropBox)
        let rotated = abs(page.rotationAngle) % 180 == 90
        print("\(rotated ? box.height : box.width) \(rotated ? box.width : box.height)")
    }
    exit(0)
}
guard args[1] == "render", args.count == 6,
      let pageNumber = Int(args[3]), pageNumber > 0,
      let maxDimension = Double(args[5]), maxDimension > 0,
      let page = document.page(at: pageNumber) else { fail("Invalid page number or parameters") }
let box = page.getBoxRect(.cropBox)
let rotated = abs(page.rotationAngle) % 180 == 90
let width = rotated ? box.height : box.width
let height = rotated ? box.width : box.height
guard width > 0, height > 0 else { fail("Empty PDF page") }
let scale = maxDimension / max(width,height)
let pixelWidth = max(1, Int((width * scale).rounded()))
let pixelHeight = max(1, Int((height * scale).rounded()))
let target = CGRect(x: 0, y: 0, width: pixelWidth, height: pixelHeight)
guard let ctx = CGContext(data: nil, width: pixelWidth, height: pixelHeight, bitsPerComponent: 8,
                          bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fail("Cannot allocate image buffer") }
ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
ctx.fill(target)
ctx.concatenate(page.getDrawingTransform(.cropBox, rect: target, rotate: 0, preserveAspectRatio: true))
ctx.drawPDFPage(page)
guard let image = ctx.makeImage(),
      let targetFile = CGImageDestinationCreateWithURL(URL(fileURLWithPath: args[4]) as CFURL, "public.png" as CFString, 1, nil) else { fail("Cannot create PNG") }
CGImageDestinationAddImage(targetFile, image, nil)
guard CGImageDestinationFinalize(targetFile) else { fail("Cannot write PNG") }
