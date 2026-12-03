#import "include/ScyllasBandKit.h"

#include "scyllasband.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <string>
#include <vector>
#include <limits>

NSErrorDomain const ScyllasBandErrorDomain = @"org.scyllasband.ScyllasBandKit";

namespace {

BOOL fail(NSError **error, SBScyllasBandErrorCode code, NSString *message) {
    if (error != nullptr) {
        *error = [NSError errorWithDomain:ScyllasBandErrorDomain code:code userInfo:@{NSLocalizedDescriptionKey: message}];
    }
    return NO;
}

NSString *last_error_or(NSString *fallback) {
    const char *detail = scyllasband_last_error();
    NSString *message = detail && detail[0] ? [NSString stringWithUTF8String:detail] : nil;
    return message.length ? message : fallback;
}

SBScyllasBandErrorCode error_code(ScyllasBandStatus status) {
    switch (status) {
        case SCYLLASBAND_ERROR_INVALID_ARGUMENT: return SBScyllasBandErrorInvalidArgument;
        case SCYLLASBAND_ERROR_CANCELLED: return SBScyllasBandErrorCancelled;
        default: return SBScyllasBandErrorRuntime;
    }
}

id json_object(const char *text) {
    if (text == nullptr || text[0] == '\0') return nil;
    NSData *data = [NSData dataWithBytes:text length:std::strlen(text)];
    return [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
}

NSString *format_value(float value) {
    // Shortest form: 2 -> "2", 2.5 -> "2.5".
    return [NSString stringWithFormat:@"%g", std::round(value * 1000.0f) / 1000.0f];
}

}  // namespace

@interface SBScyllasBandVoice ()
- (instancetype)initWithIdentifier:(NSString *)identifier languages:(NSArray<NSString *> *)languages defaultLanguage:(NSString *)defaultLanguage;
@end

@implementation SBScyllasBandVoice
- (instancetype)initWithIdentifier:(NSString *)identifier languages:(NSArray<NSString *> *)languages defaultLanguage:(NSString *)defaultLanguage {
    if ((self = [super init])) {
        _identifier = identifier.copy;
        _languages = languages.copy;
        _defaultLanguage = defaultLanguage.copy;
    }
    return self;
}
@end

@interface SBScyllasBandBundleInfo ()
- (nullable instancetype)initWithVoicesJSON:(NSDictionary *)json;
@end

@implementation SBScyllasBandBundleInfo
- (nullable instancetype)initWithVoicesJSON:(NSDictionary *)json {
    if (![json isKindOfClass:NSDictionary.class]) return nil;
    if ((self = [super init])) {
        _backend = [json[@"backend"] isKindOfClass:NSString.class] ? json[@"backend"] : @"";
        _releaseIdentifier = [json[@"release_id"] isKindOfClass:NSString.class] ? json[@"release_id"] : @"";
        _sampleRate = [json[@"sample_rate"] integerValue];
        NSMutableArray<SBScyllasBandVoice *> *voices = [NSMutableArray array];
        for (NSDictionary *voice in [json[@"voices"] isKindOfClass:NSArray.class] ? json[@"voices"] : @[]) {
            if (![voice isKindOfClass:NSDictionary.class] || ![voice[@"id"] isKindOfClass:NSString.class]) continue;
            NSArray *languages = [voice[@"languages"] isKindOfClass:NSArray.class] ? voice[@"languages"] : @[];
            NSString *fallback = languages.firstObject ?: @"en_us";
            [voices addObject:[[SBScyllasBandVoice alloc] initWithIdentifier:voice[@"id"]
                                                                   languages:languages
                                                             defaultLanguage:[voice[@"default_language"] isKindOfClass:NSString.class]
                                                                                 ? voice[@"default_language"] : fallback]];
        }
        _voices = voices.copy;
        _defaultVoice = [json[@"default_voice"] isKindOfClass:NSString.class] ? json[@"default_voice"] : (voices.firstObject.identifier ?: @"");
        if (_sampleRate <= 0 || _voices.count == 0) return nil;
    }
    return self;
}

- (nullable SBScyllasBandVoice *)voiceWithIdentifier:(NSString *)identifier {
    for (SBScyllasBandVoice *voice in self.voices) {
        if ([voice.identifier isEqualToString:identifier]) return voice;
    }
    return nil;
}
@end

@implementation SBScyllasBandDelivery

+ (SBScyllasBandDelivery *)neutral {
    return [[SBScyllasBandDelivery alloc] initWithEnergy:2 tension:2 valence:2 assertiveness:2 whisper:NO];
}

- (instancetype)initWithEnergy:(float)energy tension:(float)tension valence:(float)valence assertiveness:(float)assertiveness whisper:(BOOL)whisper {
    if ((self = [super init])) {
        auto clamp = [](float value) { return std::isfinite(value) ? std::clamp(value, 0.0f, 4.0f) : 2.0f; };
        _energy = clamp(energy);
        _tension = clamp(tension);
        _valence = clamp(valence);
        _assertiveness = clamp(assertiveness);
        _whisper = whisper;
    }
    return self;
}

- (NSString *)specification {
    return [NSString stringWithFormat:@"energy=%@,tension=%@,valence=%@,assertiveness=%@", format_value(self.energy),
                                      format_value(self.tension), format_value(self.valence), format_value(self.assertiveness)];
}

- (id)copyWithZone:(NSZone *)zone {
    return self;   // immutable
}

- (BOOL)isEqual:(id)other {
    if (![other isKindOfClass:SBScyllasBandDelivery.class]) return NO;
    return [self.specification isEqualToString:[other specification]];
}

- (NSUInteger)hash {
    return self.specification.hash;
}

@end

@implementation SBScyllasBandRequest

- (instancetype)initWithText:(NSString *)text voiceIdentifier:(NSString *)voiceIdentifier {
    if ((self = [super init])) {
        _text = text.copy;
        _voiceIdentifier = voiceIdentifier.copy;
        _delivery = SBScyllasBandDelivery.neutral;
        _speed = 1.0f;
        _normalizeText = YES;
    }
    return self;
}

- (id)copyWithZone:(NSZone *)zone {
    SBScyllasBandRequest *copy = [[SBScyllasBandRequest alloc] initWithText:self.text voiceIdentifier:self.voiceIdentifier];
    copy.language = self.language;
    copy.delivery = self.delivery;
    copy.seed = self.seed;
    copy.steps = self.steps;
    copy.quality = self.quality;
    copy.expandedDeliveryRange = self.expandedDeliveryRange;
    copy.speed = self.speed;
    copy.normalizeText = self.normalizeText;
    copy.punctuationPauseMilliseconds = self.punctuationPauseMilliseconds;
    copy.interChainPauseMilliseconds = self.interChainPauseMilliseconds;
    copy.alignmentEnabled = self.alignmentEnabled;
    copy.visemeProfiles = self.visemeProfiles;
    copy.groupSpeak = self.groupSpeak;
    return copy;
}

@end

@interface SBScyllasBandAudioChunk ()
- (instancetype)initWithSamples:(const float *)samples count:(NSInteger)count sampleRate:(NSInteger)sampleRate
                          index:(NSInteger)index chunks:(NSInteger)chunks metadata:(nullable NSString *)metadata;
@end

@implementation SBScyllasBandAudioChunk
- (instancetype)initWithSamples:(const float *)samples count:(NSInteger)count sampleRate:(NSInteger)sampleRate
                          index:(NSInteger)index chunks:(NSInteger)chunks metadata:(nullable NSString *)metadata {
    if ((self = [super init])) {
        _pcmFloat32Data = [NSData dataWithBytes:samples length:(NSUInteger)count * sizeof(float)];
        _sampleCount = count;
        _sampleRate = sampleRate;
        _chunkIndex = index;
        _chunkCount = chunks;
        _metadataJSON = metadata.copy;
    }
    return self;
}
@end

namespace {

struct StreamContext {
    __unsafe_unretained SBScyllasBandChunkStartedBlock chunkStarted;
    __unsafe_unretained SBScyllasBandAudioChunkBlock audioChunk;
    bool detailed;
};

int32_t forward_event(const ScyllasBandEvent *event, void *user_data) {
    auto *context = static_cast<StreamContext *>(user_data);
    @autoreleasepool {
        if (event->type == SCYLLASBAND_EVENT_CHUNK_STARTED && context->chunkStarted) {
            NSDictionary *metadata = json_object(event->metadata_json);
            NSString *text = [metadata isKindOfClass:NSDictionary.class] && [metadata[@"text"] isKindOfClass:NSString.class] ? metadata[@"text"] : nil;
            return context->chunkStarted(event->chunk_index, event->chunk_count, text) ? 0 : 1;
        }
        if (event->type == SCYLLASBAND_EVENT_AUDIO) {
            if (event->sample_count < 0 || (event->sample_count > 0 && event->samples == nullptr)) return 1;
            SBScyllasBandAudioChunk *chunk = [[SBScyllasBandAudioChunk alloc] initWithSamples:event->samples
                                                                                        count:(NSInteger)event->sample_count
                                                                                   sampleRate:event->sample_rate
                                                                                        index:event->chunk_index
                                                                                       chunks:event->chunk_count
                                                                                     metadata:context->detailed && event->metadata_json
                                                                                         ? [NSString stringWithUTF8String:event->metadata_json] : nil];
            return context->audioChunk(chunk) ? 0 : 1;
        }
    }
    return 0;
}

}  // namespace

@interface SBScyllasBand ()
- (BOOL)synthesizeRows:(nullable NSArray<SBScyllasBandRequest *> *)rows
               request:(SBScyllasBandRequest *)request
          chunkStarted:(nullable SBScyllasBandChunkStartedBlock)chunkStarted
            audioChunk:(SBScyllasBandAudioChunkBlock)audioChunk
                 error:(NSError **)error;
@end

@implementation SBScyllasBand {
    ScyllasBandRuntime *_runtime;
}

+ (nullable NSURL *)preferredBundleURLInDirectory:(NSURL *)directory {
    NSMutableArray<NSString *> *order = [NSMutableArray array];
#if !TARGET_OS_SIMULATOR   // Core AI runs on devices only
    if (@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)) [order addObject:@"coreai"];
#endif
    if (@available(iOS 18.0, macOS 15.0, visionOS 2.0, *)) [order addObject:@"coreml"];
    for (NSString *flavor in order) {
        NSURL *bundle = [directory URLByAppendingPathComponent:flavor isDirectory:YES];
        if ([NSFileManager.defaultManager fileExistsAtPath:[bundle URLByAppendingPathComponent:@"manifest.json"].path]) return bundle;
    }
    return nil;
}

- (nullable instancetype)initWithBundleURL:(NSURL *)bundleURL computeUnit:(SBScyllasBandComputeUnit)computeUnit error:(NSError **)error {
    if (!(self = [super init])) return nil;
    if (!bundleURL.isFileURL || bundleURL.path.length == 0) {
        fail(error, SBScyllasBandErrorInvalidArgument, @"The model bundle must be a file URL.");
        return nil;
    }
    ScyllasBandRuntimeOptions options{};
    options.bundle_dir = bundleURL.path.fileSystemRepresentation;
    options.threads = 0;
    options.accelerator = static_cast<ScyllasBandAccelerator>(computeUnit);
    const ScyllasBandStatus status = scyllasband_runtime_create(&options, &_runtime);
    if (status != SCYLLASBAND_OK) {
        fail(error, status == SCYLLASBAND_ERROR_INVALID_ARGUMENT ? SBScyllasBandErrorInvalidBundle : SBScyllasBandErrorRuntime,
             last_error_or(@"The Scylla's Band runtime could not load the bundle."));
        return nil;
    }
    _bundleInfo = [[SBScyllasBandBundleInfo alloc] initWithVoicesJSON:json_object(scyllasband_voices_json(_runtime))];
    if (_bundleInfo == nil) {
        fail(error, SBScyllasBandErrorInvalidBundle, @"The bundle declares no voices.");
        return nil;
    }
    _bundleURL = bundleURL.copy;
    return self;
}

- (void)dealloc {
    scyllasband_runtime_destroy(_runtime);
}

- (BOOL)warmUpWithVoice:(nullable NSString *)voiceIdentifier error:(NSError **)error {
    const ScyllasBandStatus status = scyllasband_warmup(_runtime, voiceIdentifier.UTF8String);
    return status == SCYLLASBAND_OK ? YES : fail(error, error_code(status), last_error_or(@"Warm-up failed."));
}

- (BOOL)synthesizeRequest:(SBScyllasBandRequest *)request
             chunkStarted:(nullable SBScyllasBandChunkStartedBlock)chunkStarted
               audioChunk:(SBScyllasBandAudioChunkBlock)audioChunk
                    error:(NSError **)error {
    return [self synthesizeRows:nil request:request chunkStarted:chunkStarted audioChunk:audioChunk error:error];
}

- (BOOL)synthesizeRecords:(NSArray<SBScyllasBandRequest *> *)records
            commonRequest:(SBScyllasBandRequest *)commonRequest
             chunkStarted:(nullable SBScyllasBandChunkStartedBlock)chunkStarted
               audioChunk:(SBScyllasBandAudioChunkBlock)audioChunk
                    error:(NSError **)error {
    if (records.count == 0 || records.count > std::numeric_limits<uint32_t>::max())
        return fail(error, SBScyllasBandErrorInvalidArgument, @"Records are required.");
    return [self synthesizeRows:records request:commonRequest chunkStarted:chunkStarted audioChunk:audioChunk error:error];
}

- (BOOL)synthesizeRows:(nullable NSArray<SBScyllasBandRequest *> *)rows
               request:(SBScyllasBandRequest *)request
          chunkStarted:(nullable SBScyllasBandChunkStartedBlock)chunkStarted
            audioChunk:(SBScyllasBandAudioChunkBlock)audioChunk
                 error:(NSError **)error {
    // Snapshot the request before callbacks can mutate caller-owned controls.
    __attribute__((objc_precise_lifetime)) SBScyllasBandRequest *snapshot = [request copy];
    request = snapshot;
    if (!audioChunk || (!rows && (request.text.length == 0 || (!request.groupSpeak && request.voiceIdentifier.length == 0))))
        return fail(error, SBScyllasBandErrorInvalidArgument, @"Text, voice (unless tagged) and audio callback are required.");
    if (!std::isfinite(request.speed) || !(request.speed > 0) || request.steps < 0 ||
        request.steps > std::numeric_limits<int32_t>::max())
        return fail(error, SBScyllasBandErrorInvalidArgument, @"Speed must be finite and positive; steps must fit int32.");
    if (request.visemeProfiles > 7 || (request.visemeProfiles && !request.alignmentEnabled) ||
        (!rows && !request.groupSpeak && request.interChainPauseMilliseconds != 0))
        return fail(error, SBScyllasBandErrorInvalidArgument, @"Invalid animation profiles or inter-chain pause.");
    __attribute__((objc_precise_lifetime)) NSString *delivery = request.expandedDeliveryRange
        ? [@"range=expanded," stringByAppendingString:request.delivery.specification]
        : request.delivery.specification;
    ScyllasBandRequest native;
    scyllasband_request_init(&native);
    const ScyllasBandStatus presetStatus = scyllasband_request_set_quality(&native, static_cast<ScyllasBandQuality>(request.quality));
    if (presetStatus != SCYLLASBAND_OK) return fail(error, error_code(presetStatus), last_error_or(@"Invalid quality preset."));
    native.text = request.text.UTF8String;
    native.voice_id = request.voiceIdentifier.UTF8String;
    native.language = request.language.UTF8String;
    native.delivery = delivery.UTF8String;
    native.speed = request.speed;
    if (request.steps > 0) native.steps = static_cast<int32_t>(request.steps);
    native.normalize_text = request.normalizeText ? 1 : 0;
    if (request.seed != nil) {
        native.seed = request.seed.unsignedLongLongValue;
        native.has_seed = 1;
    }
    ScyllasBandTimingV3 timing;
    scyllasband_timing_v3_init(&timing);
    timing.base.base.punctuation_pause_ms = request.punctuationPauseMilliseconds;
    timing.base.alignment = request.alignmentEnabled ? 1 : 0;
    timing.profiles = static_cast<uint32_t>(request.visemeProfiles);
    const bool detailed = rows != nil || request.groupSpeak || request.alignmentEnabled || request.punctuationPauseMilliseconds != 0;
    StreamContext context{chunkStarted, audioChunk, detailed};
    ScyllasBandStatus status;
    if (rows) {
        struct OwnedRow { std::string text, voice, language, delivery; };
        std::vector<OwnedRow> owned;
        owned.reserve(rows.count);
        for (SBScyllasBandRequest *record in rows) {
            if (![record isKindOfClass:SBScyllasBandRequest.class] || record.voiceIdentifier.length == 0)
                return fail(error, SBScyllasBandErrorInvalidArgument, @"Each record needs a voice.");
            NSString *spec = record.expandedDeliveryRange
                ? [@"range=expanded," stringByAppendingString:record.delivery.specification]
                : record.delivery.specification;
            owned.push_back({record.text.UTF8String ?: "", record.voiceIdentifier.UTF8String ?: "",
                record.language.UTF8String ?: "", spec.UTF8String ?: ""});
        }
        std::vector<ScyllasBandRecord> records;
        records.reserve(owned.size());
        for (const auto& row : owned)
            records.push_back({row.text.c_str(), row.voice.c_str(), row.language.c_str(), row.delivery.c_str()});
        status = scyllasband_synthesize_records_stream(_runtime, records.data(), static_cast<uint32_t>(records.size()),
            &native, &timing.base.base, request.interChainPauseMilliseconds, forward_event, &context);
    } else if (request.groupSpeak) {
        status = scyllasband_synthesize_group_stream(_runtime, &native, &timing.base.base,
            request.interChainPauseMilliseconds, forward_event, &context);
    } else {
        status = scyllasband_synthesize_stream_with_timing(_runtime, &native, &timing.base.base, forward_event, &context);
    }
    if (status == SCYLLASBAND_OK) return YES;
    return fail(error, error_code(status), status == SCYLLASBAND_ERROR_CANCELLED ? @"Synthesis was cancelled." : last_error_or(@"Synthesis failed."));
}

- (void)requestCancellation {
    scyllasband_cancel(_runtime);
}

@end
