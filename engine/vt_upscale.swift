// Video to 4K with Apple's video super-resolution (VideoToolbox VTSuperResolutionScaler, macOS 26+).
//
// The user, 5 December 2026: «кнопка зробити в 4К портить… блимають пікселі різні постійно». Real-ESRGAN redrew every
// frame on its own (an image model), so fine texture changed from frame to frame. Apple's scaler in its video mode takes
// the previous source and output frames, so detail stays put. It scales ×4 (1280×720 → 5120×2880); the frame is then
// brought to the 4K box on the GPU and encoded by the hardware encoder. No PNG frames on disk.
//
//   vt_upscale --check                       status: unsupported | download | ready (exit 0)
//   vt_upscale --download                    fetches Apple's model for this Mac (system asset), prints percent lines
//   vt_upscale IN OUT [--width 3840 --height 2160 --bitrate 45000000]
//                                            prints «frames N» first and «frame i» lines; video only, audio is muxed
//                                            by the caller. Exit 3 when the model is not on this Mac yet.
import AVFoundation
import CoreVideo
import Foundation
import VideoToolbox

func fail(_ text: String, _ code: Int32 = 1) -> Never {
    FileHandle.standardError.write((text + "\n").data(using: .utf8)!)
    exit(code)
}

func say(_ text: String) {
    print(text)
    fflush(stdout)
}

guard #available(macOS 26.0, *) else { fail("unsupported: macOS 26 or newer is needed", 4) }

let arguments = Array(CommandLine.arguments.dropFirst())

func configuration(_ width: Int, _ height: Int) -> VTSuperResolutionScalerConfiguration? {
    VTSuperResolutionScalerConfiguration(frameWidth: width, frameHeight: height, scaleFactor: 4, inputType: .video,
                                         usePrecomputedFlow: false, qualityPrioritization: .normal,
                                         revision: VTSuperResolutionScalerConfiguration.defaultRevision)
}

if arguments.first == "--check" || arguments.first == "--download" {
    guard VTSuperResolutionScalerConfiguration.isSupported, let probe = configuration(1280, 720) else {
        say("unsupported"); exit(0)
    }
    if probe.configurationModelStatus == .ready { say("ready"); exit(0) }
    if arguments.first == "--check" { say("download"); exit(0) }
    let done = DispatchSemaphore(value: 0)
    var failure: Error?
    probe.downloadConfigurationModel { error in failure = error; done.signal() }
    while done.wait(timeout: .now() + 1) == .timedOut {
        say(String(format: "download %.0f", probe.configurationModelPercentageAvailable * 100))
    }
    if let failure { fail("download failed: \(failure.localizedDescription)") }
    say("ready"); exit(0)
}

guard arguments.count >= 2 else { fail("usage: vt_upscale IN OUT [--width W --height H --bitrate B]") }
let input = URL(fileURLWithPath: arguments[0]), output = URL(fileURLWithPath: arguments[1])
func option(_ name: String, _ fallback: Int) -> Int {
    if let i = arguments.firstIndex(of: name), i + 1 < arguments.count, let value = Int(arguments[i + 1]) { return value }
    return fallback
}
let boxWidth = option("--width", 3840), boxHeight = option("--height", 2160), bitrate = option("--bitrate", 45_000_000)

let asset = AVURLAsset(url: input)
let semaphore = DispatchSemaphore(value: 0)
var loadedTrack: AVAssetTrack?
var trackSize = CGSize.zero, trackTransform = CGAffineTransform.identity, trackFps: Float = 25, trackFrames = 0
Task {
    if let track = try? await asset.loadTracks(withMediaType: .video).first {
        loadedTrack = track
        trackSize = (try? await track.load(.naturalSize)) ?? .zero
        trackTransform = (try? await track.load(.preferredTransform)) ?? .identity
        trackFps = (try? await track.load(.nominalFrameRate)) ?? 25
        let seconds = (try? await asset.load(.duration))?.seconds ?? 0
        trackFrames = Int((seconds * Double(trackFps)).rounded())
    }
    semaphore.signal()
}
semaphore.wait()
guard let track = loadedTrack, trackSize.width > 0 else { fail("no video track") }
let sourceWidth = Int(trackSize.width), sourceHeight = Int(trackSize.height)
guard let config = configuration(sourceWidth, sourceHeight) else {
    fail("unsupported size \(sourceWidth)×\(sourceHeight): Apple's video scaler takes up to 1920×1080", 4)
}
guard config.configurationModelStatus == .ready else { fail("model not downloaded", 3) }

// the output keeps the picture's shape inside the box, both sides even
let fit = min(Double(boxWidth) / Double(sourceWidth), Double(boxHeight) / Double(sourceHeight))
let outWidth = Int((Double(sourceWidth) * fit / 2).rounded()) * 2, outHeight = Int((Double(sourceHeight) * fit / 2).rounded()) * 2

let processor = VTFrameProcessor()
do { try processor.startSession(configuration: config) } catch { fail("session: \(error.localizedDescription)") }

let formats = config.__frameSupportedPixelFormats.map { $0.uint32Value }
guard let format = formats.first else { fail("no pixel format") }
var readerSettings = config.sourcePixelBufferAttributes
readerSettings[kCVPixelBufferPixelFormatTypeKey as String] = format
let reader: AVAssetReader
do { reader = try AVAssetReader(asset: asset) } catch { fail("reader: \(error.localizedDescription)") }
let trackOutput = AVAssetReaderTrackOutput(track: track, outputSettings: readerSettings)
trackOutput.alwaysCopiesSampleData = false
reader.add(trackOutput)

func pool(_ attributes: [String: Any], _ width: Int, _ height: Int, _ format: OSType) -> CVPixelBufferPool {
    var attrs = attributes
    attrs[kCVPixelBufferWidthKey as String] = width
    attrs[kCVPixelBufferHeightKey as String] = height
    attrs[kCVPixelBufferPixelFormatTypeKey as String] = format
    attrs[kCVPixelBufferIOSurfacePropertiesKey as String] = [String: Any]()
    var made: CVPixelBufferPool?
    CVPixelBufferPoolCreate(nil, [kCVPixelBufferPoolMinimumBufferCountKey as String: 4] as CFDictionary, attrs as CFDictionary, &made)
    guard let made else { fail("pixel buffer pool") }
    return made
}
let scaledPool = pool(config.destinationPixelBufferAttributes, sourceWidth * 4, sourceHeight * 4, format)

try? FileManager.default.removeItem(at: output)
let writer: AVAssetWriter
do { writer = try AVAssetWriter(outputURL: output, fileType: .mp4) } catch { fail("writer: \(error.localizedDescription)") }
let writerInput = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: outWidth, AVVideoHeightKey: outHeight,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: bitrate, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
                                      AVVideoExpectedSourceFrameRateKey: trackFps],
])
writerInput.expectsMediaDataInRealTime = false
writerInput.transform = trackTransform
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: writerInput, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
    kCVPixelBufferWidthKey as String: outWidth, kCVPixelBufferHeightKey as String: outHeight,
    kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any](),
])
writer.add(writerInput)

var transfer: VTPixelTransferSession?
VTPixelTransferSessionCreate(allocator: nil, pixelTransferSessionOut: &transfer)
guard let transfer else { fail("transfer session") }
VTSessionSetProperty(transfer, key: kVTPixelTransferPropertyKey_ScalingMode, value: kVTScalingMode_Normal)
VTSessionSetProperty(transfer, key: kVTPixelTransferPropertyKey_DownsamplingMode, value: kVTDownsamplingMode_Average)

guard reader.startReading() else { fail("read: \(reader.error?.localizedDescription ?? "")") }
guard writer.startWriting() else { fail("write: \(writer.error?.localizedDescription ?? "")") }
writer.startSession(atSourceTime: .zero)
say("frames \(trackFrames)")

var previousSource: VTFrameProcessorFrame?, previousOutput: VTFrameProcessorFrame?
var count = 0, first: CMTime?
while let sample = trackOutput.copyNextSampleBuffer() {
    guard let pixels = CMSampleBufferGetImageBuffer(sample) else { continue }
    let time = CMSampleBufferGetPresentationTimeStamp(sample)
    if first == nil { first = time }
    let stamp = CMTimeSubtract(time, first!)
    var scaled: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(nil, scaledPool, &scaled)
    guard let scaled, let source = VTFrameProcessorFrame(buffer: pixels, presentationTimeStamp: stamp),
          let target = VTFrameProcessorFrame(buffer: scaled, presentationTimeStamp: stamp),
          let parameters = VTSuperResolutionScalerParameters(sourceFrame: source, previousFrame: previousSource,
                                                             previousOutputFrame: previousOutput, opticalFlow: nil,
                                                             submissionMode: .sequential, destinationFrame: target)
    else { fail("frame \(count): buffers") }
    let done = DispatchSemaphore(value: 0)
    var failure: Error?
    processor.process(parameters: parameters) { _, error in failure = error; done.signal() }
    done.wait()
    if let failure { fail("frame \(count): \(failure.localizedDescription)") }
    previousSource = source
    previousOutput = target
    guard let writerPool = adaptor.pixelBufferPool else { fail("writer pool: \(writer.error?.localizedDescription ?? "")") }
    var final: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(nil, writerPool, &final)
    guard let final else { fail("frame \(count): output buffer") }
    let status = VTPixelTransferSessionTransferImage(transfer, from: scaled, to: final)
    if status != noErr { fail("frame \(count): scale \(status)") }
    while !writerInput.isReadyForMoreMediaData { usleep(2000) }
    if !adaptor.append(final, withPresentationTime: stamp) { fail("frame \(count): \(writer.error?.localizedDescription ?? "append")") }
    count += 1
    say("frame \(count)")
}
if reader.status == .failed { fail("read: \(reader.error?.localizedDescription ?? "")") }
processor.endSession()
writerInput.markAsFinished()
let finished = DispatchSemaphore(value: 0)
writer.finishWriting { finished.signal() }
finished.wait()
if writer.status != .completed { fail("write: \(writer.error?.localizedDescription ?? "")") }
say("done \(count) \(outWidth)x\(outHeight)")
