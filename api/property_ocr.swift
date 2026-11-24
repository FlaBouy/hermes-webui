import Foundation
import Vision
import ImageIO
let data = FileHandle.standardInput.readDataToEndOfFile()
guard data.count <= 16777216 else { exit(2) }
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = false
req.recognitionLanguages = ["en-US"]
let handler = VNImageRequestHandler(data: data, options: [:])
do {
 try handler.perform([req])
 let rows = (req.results ?? []).compactMap { o -> [String: Any]? in
  guard let t=o.topCandidates(1).first else { return nil }
  return ["text": t.string, "confidence": t.confidence, "x":o.boundingBox.origin.x, "y":o.boundingBox.origin.y, "w":o.boundingBox.width, "h":o.boundingBox.height]
 }
 let encoded=try JSONSerialization.data(withJSONObject: rows)
 FileHandle.standardOutput.write(encoded)
} catch { exit(3) }
