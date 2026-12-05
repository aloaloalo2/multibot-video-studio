// The export's frame compositing, shared by the export (gpu_render.swift) and the native preview
// (preview_engine.swift): the project model, the video readers and Composer.frame. Built together with either as
// main.swift (gpu_export._build, preview_engine build).
import Foundation
import AVFoundation
import CoreImage
import CoreVideo
import Metal

struct Project: Decodable { let width: Int; let height: Int; let fps: Int32; let duration: Double; let scenes: [Scene] }
struct Scene: Decodable { let start: Double; let end: Double; let color: String; let layers: [Layer] }
struct Gradient: Decodable { let colors: [String]; let points: [[Double]]; let speed: Double?; let amplitude: Double?; let softness: Double? }
struct Layer: Decodable { let kind: String; let source: String; let width: Double; let height: Double; let trim_start: Double; let first: Int; let frames: [[Double]]; let gradient: Gradient?; let alphaFrames: [Double]?; let group: String?; let groupAlpha: [Double]? }

func fail(_ message: String) -> Never { FileHandle.standardError.write(Data((message + "\n").utf8)); exit(1) }
func color(_ hex: String) -> CIColor {
    let clean = hex.trimmingCharacters(in: CharacterSet(charactersIn: "#"))
    let value = UInt64(clean, radix: 16) ?? 0x101114
    return CIColor(red: CGFloat((value >> 16) & 255)/255, green: CGFloat((value >> 8) & 255)/255, blue: CGFloat(value & 255)/255, alpha: 1)
}

let gradientKernelSource = """
kernel vec4 gradient(vec3 c0, vec3 c1, vec3 c2, vec3 c3,
                     vec2 p0, vec2 p1, vec2 p2, vec2 p3,
                     float phase, float amplitude, float softness, vec2 size) {
    vec2 uv = (destCoord() - vec2(0.5,0.5)) / (size - vec2(1.0,1.0));
    uv.y = 1.0 - uv.y;
    vec2 q0 = clamp(p0 + amplitude*vec2(sin(phase),cos(phase*0.82)), 0.02, 0.98);
    vec2 q1 = clamp(p1 + amplitude*vec2(sin(phase+1.7),cos(phase*0.82+1.3)), 0.02, 0.98);
    vec2 q2 = clamp(p2 + amplitude*vec2(sin(phase+3.4),cos(phase*0.82+2.6)), 0.02, 0.98);
    vec2 q3 = clamp(p3 + amplitude*vec2(sin(phase+5.1),cos(phase*0.82+3.9)), 0.02, 0.98);
    vec2 d0 = uv-q0; vec2 d1 = uv-q1; vec2 d2 = uv-q2; vec2 d3 = uv-q3;
    float w0 = 1.0/pow(dot(d0,d0)+softness,1.8);
    float w1 = 1.0/pow(dot(d1,d1)+softness,1.8);
    float w2 = 1.0/pow(dot(d2,d2)+softness,1.8);
    float w3 = 1.0/pow(dot(d3,d3)+softness,1.8);
    return vec4((c0*w0+c1*w1+c2*w2+c3*w3)/(w0+w1+w2+w3),1.0);
}
"""
let gradientKernel = CIColorKernel(source:gradientKernelSource)
func gradientImage(_ config: Gradient, _ time: Double) -> CIImage {
    guard config.colors.count == 4, config.points.count == 4, config.points.allSatisfy({$0.count == 2}), let kernel=gradientKernel else { fail("Invalid gradient") }
    func rgb(_ hex:String) -> CIVector {
        guard let n=UInt64(hex.trimmingCharacters(in:CharacterSet(charactersIn:"#")),radix:16) else { fail("Invalid gradient color") }
        return CIVector(x:CGFloat((n>>16)&255)/255,y:CGFloat((n>>8)&255)/255,z:CGFloat(n&255)/255)
    }
    let phase=time*(config.speed ?? 0.05)*2*Double.pi
    let args:[Any]=config.colors.map(rgb)+config.points.map{CIVector(x:$0[0],y:$0[1])}+[phase,config.amplitude ?? 0.14,config.softness ?? 0.1,CIVector(x:320,y:180)]
    guard let result=kernel.apply(extent:CGRect(x:0,y:0,width:320,height:180),arguments:args) else { fail("Cannot render gradient") }
    return result
}

protocol VideoSource: AnyObject {
    var alphaFrameOffset: Int { get }
    func image(_ time: Double) -> CIImage?
    func close()
}

final class SequentialVideo: VideoSource {
    let reader: AVAssetReader
    let output: AVAssetReaderTrackOutput
    var next: CMSampleBuffer?
    var current: CVPixelBuffer?
    let sourceFPS: Double
    let outputFPS: Double
    var outputOffset: Double = 0
    var alphaFrameOffset: Int = 0
    // HEVC with alpha written by FFmpeg's hevc_videotoolbox (the studio's motion-code renders) holds straight colour
    // but is labelled premultiplied, and AVFoundation hands it over as such: Core Image then read every soft edge pixel
    // at full brightness and letters got a ring of light dots in the export (26 November 2026, «що з якістю
    // тексту?»). FFmpeg's own decoder, the CPU path, reads it as straight, so it is premultiplied here to match.
    // ProRes 4444 comes out of AVFoundation premultiplied already and is left alone.
    var straightAlpha = false
    init(_ path: String, _ start: Double, _ duration: Double, _ targetFPS: Double) throws {
        outputFPS = targetFPS
        let asset = AVURLAsset(url: URL(fileURLWithPath: path))
        guard let track = asset.tracks(withMediaType: .video).first else { throw NSError(domain:"GPUPrototype", code:1, userInfo:[NSLocalizedDescriptionKey:"Video stream unavailable: \(URL(fileURLWithPath:path).lastPathComponent)"]) }
        if let description = track.formatDescriptions.first {
            let format = description as! CMFormatDescription
            let subtype = CMFormatDescriptionGetMediaSubType(format)
            let alpha = (CMFormatDescriptionGetExtension(format, extensionKey: kCMFormatDescriptionExtension_ContainsAlphaChannel) as? Bool) ?? false
            straightAlpha = alpha && (subtype == kCMVideoCodecType_HEVC || subtype == kCMVideoCodecType_HEVCWithAlpha || subtype == 0x68657631)   // hvc1, muxa, hev1
        }
        sourceFPS = track.nominalFrameRate > 0 ? Double(track.nominalFrameRate) : 25
        reader = try AVAssetReader(asset: asset)
        let attrs: [String: Any] = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferMetalCompatibilityKey as String: true]
        output = AVAssetReaderTrackOutput(track: track, outputSettings: attrs)
        output.alwaysCopiesSampleData = false
        guard reader.canAdd(output) else { throw NSError(domain:"GPUPrototype", code:2, userInfo:[NSLocalizedDescriptionKey:"Cannot decode video"]) }
        reader.add(output)
        // Reading from exactly the trim point can return an earlier frame with
        // its timestamp clipped to that point. Seek a little earlier and skip
        // samples before the requested start, matching the software renderer.
        reader.timeRange = CMTimeRange(start: CMTime(seconds: max(0,start-2/max(1,sourceFPS)), preferredTimescale: 60000), duration: CMTime(seconds: duration + 2, preferredTimescale: 60000))
        guard reader.startReading() else { throw reader.error ?? NSError(domain:"GPUPrototype", code:3) }
        next = output.copyNextSampleBuffer()
        // A start inside the video's last frame leaves no sample at or after it: the last one skipped is that frame, and
        // it is held (PARALAXE, 2 December 2026: «Cannot read a visual source» failed the export for 0.01 s).
        var skipped: CVImageBuffer? = nil
        while let sample = next, CMSampleBufferGetPresentationTimeStamp(sample).seconds < start - 0.000001 {
            skipped = CMSampleBufferGetImageBuffer(sample) ?? skipped
            next = output.copyNextSampleBuffer()
        }
        if next == nil { current = skipped }
        if let first = next {
            let firstTime = CMSampleBufferGetPresentationTimeStamp(first).seconds
            alphaFrameOffset = max(0,Int(((firstTime - max(0,start))*outputFPS).rounded()))
            outputOffset = Double(alphaFrameOffset)/outputFPS + 0.5/outputFPS - 0.000001
        }
    }
    func image(_ time: Double) -> CIImage? {
        let threshold = time + outputOffset
        while let sample = next, CMSampleBufferGetPresentationTimeStamp(sample).seconds <= threshold {
            current = CMSampleBufferGetImageBuffer(sample)
            next = output.copyNextSampleBuffer()
        }
        if current == nil, let sample = next {
            current = CMSampleBufferGetImageBuffer(sample)
            next = output.copyNextSampleBuffer()
        }
        return current.map { straightAlpha ? CIImage(cvPixelBuffer: $0).premultiplyingAlpha() : CIImage(cvPixelBuffer: $0) }
    }
    func close() { reader.cancelReading() }
}

struct ComposeError: Error, CustomStringConvertible { let description: String }

// One frame of a scene, the way the export draws it: the scene's colour, then each layer at its place, size and
// opacity for that frame, frame groups composited first and faded as one picture at their top layer's place (user,
// 22 November 2026: «перехід використовує групи, а не кожен слой»). The export (gpu_render.swift) and the preview
// (preview_engine.swift) both draw with this, so the preview is the export (user, 5 December 2026).
final class Composer {
    let width: Int
    let height: Int
    let fps: Double
    var imageCache: [String: CIImage] = [:]
    var bounds: CGRect { CGRect(x: 0, y: 0, width: width, height: height) }
    init(width: Int, height: Int, fps: Double) { self.width = width; self.height = height; self.fps = fps }

    func frame(_ scene: Scene, _ local: Int, _ readers: [Int: VideoSource]) throws -> CIImage {
        var groupTop: [String: Int] = [:]
        for (index,layer) in scene.layers.enumerated() { if let g=layer.group { groupTop[g]=index } }
        var composite=CIImage(color:color(scene.color)).cropped(to:bounds)
        var groups: [String: CIImage] = [:]
        var groupFade: [String: Double] = [:]
        func flush(_ index: Int) {
            for (g,top) in groupTop where top==index {
                guard let picture=groups[g] else { continue }
                let fade=groupFade[g] ?? 1
                if fade<=0.000001 { continue }
                composite=(fade<0.999999 ? picture.applyingFilter("CIColorMatrix",parameters:["inputAVector":CIVector(x:0,y:0,z:0,w:fade)]) : picture).composited(over:composite)
            }
        }
        for (index,layer) in scene.layers.enumerated() {
            defer { flush(index) }
            let n=local-layer.first
            if n<0 || n>=layer.frames.count { continue }
            let f=layer.frames[n]; if f.count<4 { continue }
            var alpha=f[3]
            if layer.kind == "video", let reader=readers[index], let values=layer.alphaFrames, !values.isEmpty {
                alpha=values[min(values.count-1,max(0,n+reader.alphaFrameOffset))]
            }
            if alpha<=0.000001 { continue }
            let original: CIImage?
            if layer.kind == "gradient" {
                guard let config=layer.gradient else { throw ComposeError(description:"Gradient configuration missing") }
                original=gradientImage(config,layer.trim_start+Double(local)/fps)
            }
            else if layer.kind == "video" { original=readers[index]?.image(layer.trim_start+Double(local)/fps) }
            else {
                if imageCache[layer.source] == nil { imageCache[layer.source]=CIImage(contentsOf: URL(fileURLWithPath:layer.source)) }
                original=imageCache[layer.source]
            }
            guard var image=original else { throw ComposeError(description:"Cannot read a visual source: \(URL(fileURLWithPath:layer.source).lastPathComponent)") }
            let extent=image.extent
            if extent.width<=0 || extent.height<=0 { continue }
            let drawWidth=layer.width*f[2],drawHeight=layer.height*f[2]
            if drawWidth<=0 || drawHeight<=0 { continue }
            image=image.transformed(by:CGAffineTransform(translationX:-extent.origin.x,y:-extent.origin.y))
            image=image.transformed(by:CGAffineTransform(scaleX:drawWidth/extent.width,y:drawHeight/extent.height))
            image=image.transformed(by:CGAffineTransform(translationX:f[0],y:Double(height)-f[1]-drawHeight))
            if layer.kind == "gradient" { image=image.cropped(to:CGRect(x:f[0],y:Double(height)-f[1]-drawHeight,width:drawWidth,height:drawHeight)) }
            if alpha<0.999999 { image=image.applyingFilter("CIColorMatrix",parameters:["inputAVector":CIVector(x:0,y:0,z:0,w:alpha)]) }
            if let g=layer.group {
                if groupFade[g]==nil, let values=layer.groupAlpha, !values.isEmpty { groupFade[g]=values[min(values.count-1,max(0,n))] }
                groups[g]=image.composited(over:groups[g] ?? CIImage.empty())
                continue
            }
            composite=image.composited(over:composite)
        }
        return composite
    }

    // Keep long projects from retaining every picture ever used.
    func trimCache() { if imageCache.count > 128 { imageCache.removeAll(keepingCapacity:true) } }
}

