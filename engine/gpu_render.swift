// The GPU export: draws gpu-project.json (gpu_prepare.py) frame by frame with gpu_compose.swift's Composer and encodes
// it on the Mac's hardware encoder. Built as main.swift together with gpu_compose.swift (gpu_export._build).
import Foundation
import AVFoundation
import CoreImage
import CoreVideo
import Metal

let args = CommandLine.arguments
if args.count != 3 { fail("Usage: gpu_render project.json output.mp4") }
let start = Date()
let project = try JSONDecoder().decode(Project.self, from: Data(contentsOf: URL(fileURLWithPath: args[1])))
let outputURL = URL(fileURLWithPath: args[2])
if FileManager.default.fileExists(atPath: outputURL.path) { fail("Output already exists") }
guard let device = MTLCreateSystemDefaultDevice() else { fail("Metal unavailable") }
let context = CIContext(mtlDevice: device, options: [.cacheIntermediates: false, .workingColorSpace: NSNull()])
let writer = try AVAssetWriter(outputURL: outputURL, fileType: .mp4)
let environment = ProcessInfo.processInfo.environment
let codec = environment["GPU_CODEC"] == "hevc" ? AVVideoCodecType.hevc : AVVideoCodecType.h264
let bitrate = Int(environment["GPU_BITRATE"] ?? "4000000") ?? 4000000
let videoSettings: [String: Any] = [AVVideoCodecKey: codec, AVVideoWidthKey: project.width, AVVideoHeightKey: project.height,
 AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
                           AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
                           AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2],
 AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: bitrate, AVVideoExpectedSourceFrameRateKey: Int(project.fps), AVVideoMaxKeyFrameIntervalKey: Int(project.fps)*2,
  // the Mac's one hardware encoder held a frame twice as long as its drawing: speed first made a 2-minute chunk 31%
  // faster for a structural similarity 0.2 dB lower at the same bitrate (25 November 2026)
  "PrioritizeEncodingSpeedOverQuality": true]]
let input = AVAssetWriterInput(mediaType: .video, outputSettings: videoSettings); input.expectsMediaDataInRealTime = false
let attrs: [String: Any] = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: project.width,
 kCVPixelBufferHeightKey as String: project.height, kCVPixelBufferMetalCompatibilityKey as String: true, kCVPixelBufferIOSurfacePropertiesKey as String: [:]]
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: attrs)
guard writer.canAdd(input) else { fail("Cannot add output video") }; writer.add(input)
guard writer.startWriting() else { fail("Writer start failed: \(String(describing:writer.error))") }; writer.startSession(atSourceTime: .zero)
let bounds = CGRect(x: 0,y: 0,width: project.width,height: project.height)
let deviceColorSpace = CGColorSpaceCreateDeviceRGB()
let composer = Composer(width: project.width, height: project.height, fps: Double(project.fps))
var frameNumber: Int64 = 0
// A scene's videos are opened (seek, decode up to the first frame: about 0.15 s each) on another thread while the scene
// before it is drawn; opening them in turn left the GPU idle some 15 s in a 24-minute film (25 November 2026).
final class OpenedVideos {
    let ready = DispatchSemaphore(value: 0)
    var readers: [Int: VideoSource] = [:]
    var error: Error?
}
let opening = DispatchQueue(label: "gpu-render.open-videos")
func openVideos(_ scene: Scene) -> OpenedVideos {
    let opened = OpenedVideos()
    opening.async {
        do {
            for (index,layer) in scene.layers.enumerated() where layer.kind == "video" {
                opened.readers[index] = try SequentialVideo(layer.source,layer.trim_start,scene.end-scene.start,Double(project.fps))
            }
        } catch { opened.error = error }
        opened.ready.signal()
    }
    return opened
}
// The GPU draws a frame while the main thread reads the videos and builds the next one, and a second thread hands each
// finished frame to the encoder in order: one frame after another left the GPU waiting for the processor and the
// processor for the GPU. Without dithering the destination gets exactly the pixels context.render drew.
let encoding = DispatchQueue(label: "gpu-render.encode")
let inFlight = DispatchSemaphore(value: 3)
func draw(_ composite: CIImage, _ buffer: CVPixelBuffer, _ time: Int64) {
    inFlight.wait()
    let destination = CIRenderDestination(pixelBuffer: buffer)
    destination.colorSpace = deviceColorSpace
    destination.isDithered = false
    let task: CIRenderTask
    do { task = try context.startTask(toRender: composite, from: bounds, to: destination, at: .zero) }
    catch { fail("Cannot draw a frame: \(error)") }
    encoding.async {
        do { _ = try task.waitUntilCompleted() } catch { fail("GPU frame failed: \(error)") }
        while !input.isReadyForMoreMediaData {
            if writer.status == .failed || writer.status == .cancelled { fail("Video writer stopped: \(String(describing:writer.error))") }
            Thread.sleep(forTimeInterval:0.001)
        }
        guard adaptor.append(buffer,withPresentationTime:CMTime(value:time,timescale:project.fps)) else { fail("Frame write failed: \(String(describing:writer.error))") }
        inFlight.signal()
    }
}
var nextVideos = project.scenes.first.map(openVideos)
for (sceneIndex, scene) in project.scenes.enumerated() {
    guard let opened = nextVideos else { break }
    opened.ready.wait()
    if let error = opened.error { throw error }
    let readers = opened.readers
    nextVideos = sceneIndex + 1 < project.scenes.count ? openVideos(project.scenes[sceneIndex + 1]) : nil
    let frameCount = Int(((scene.end-scene.start)*Double(project.fps)).rounded())
    for local in 0..<frameCount {
        autoreleasepool {
            guard let pool=adaptor.pixelBufferPool else { fail("Missing output buffers") }
            var buffer: CVPixelBuffer?
            guard CVPixelBufferPoolCreatePixelBuffer(nil,pool,&buffer)==kCVReturnSuccess, let buffer else { fail("Cannot allocate output frame") }
            let composite: CIImage
            do { composite=try composer.frame(scene,local,readers) } catch { fail("\(error)") }
            draw(composite,buffer,frameNumber)
            frameNumber += 1
        }
    }
    encoding.sync {}   // the scene's video frames stay readable until its last frame is drawn
    for reader in readers.values { reader.close() }
    composer.trimCache()
    print("scene \(sceneIndex+1)/\(project.scenes.count) frames=\(frameNumber)")
    fflush(stdout)
}
encoding.sync {}
input.markAsFinished();let done=DispatchSemaphore(value:0);writer.finishWriting { done.signal() };done.wait()
guard writer.status == .completed else { fail("Video writer failed: \(String(describing:writer.error))") }
print("GPU device=\(device.name) frames=\(frameNumber) seconds=\(String(format:"%.2f",Date().timeIntervalSince(start)))")
