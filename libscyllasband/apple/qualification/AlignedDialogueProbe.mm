// Run on an Apple host with a complete Core ML/Core AI bundle and ScyllasBandKit linked.
#import "ScyllasBandKit.h"
#include <cstdlib>

static void require(bool condition, NSString *message) {
    if (!condition) { NSLog(@"FAIL: %@", message); std::exit(1); }
}
int main(int argc, char **argv) {
    @autoreleasepool {
        require(argc == 2, @"Pass a bundle directory");
        NSError *error = nil;
        SBScyllasBand *runtime = [[SBScyllasBand alloc] initWithBundleURL:
            [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]]
            computeUnit:SBScyllasBandComputeUnitCPU error:&error];
        require(runtime != nil, error.localizedDescription);
        SBScyllasBandRequest *plain = [[SBScyllasBandRequest alloc] initWithText:@"Hello world." voiceIdentifier:@"scylla"];
        plain.seed = @5; plain.steps = 2;
        NSMutableData *baseline = [NSMutableData data];
        require([runtime synthesizeRequest:plain chunkStarted:nil audioChunk:^BOOL(SBScyllasBandAudioChunk *chunk) {
            [baseline appendData:chunk.pcmFloat32Data]; return YES;
        } error:&error], error.localizedDescription);
        SBScyllasBandRequest *timed = [plain copy];
        timed.alignmentEnabled = YES;
        timed.visemeProfiles = SBScyllasBandVisemeProfileOVR | SBScyllasBandVisemeProfileARKit | SBScyllasBandVisemeProfileLive2D;
        NSMutableData *aligned = [NSMutableData data];
        require([runtime synthesizeRequest:timed chunkStarted:nil audioChunk:^BOOL(SBScyllasBandAudioChunk *chunk) {
            [aligned appendData:chunk.pcmFloat32Data];
            require(chunk.metadataJSON.length > 0, @"Missing metadata");
            return YES;
        } error:&error], error.localizedDescription);
        require([aligned isEqualToData:baseline], @"Alignment changed PCM");
        SBScyllasBandRequest *second = [[SBScyllasBandRequest alloc] initWithText:@"Bonjour, merci." voiceIdentifier:@"ink"];
        second.language = @"fr";
        timed.interChainPauseMilliseconds = 100.1;
        timed.punctuationPauseMilliseconds = 260;
        __block long long offset = 0, pauses = 0;
        NSMutableData *dialogue = [NSMutableData data];
        require([runtime synthesizeRecords:@[plain, second] commonRequest:timed chunkStarted:nil audioChunk:^BOOL(SBScyllasBandAudioChunk *chunk) {
            NSDictionary *meta = [NSJSONSerialization JSONObjectWithData:[chunk.metadataJSON dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
            require([meta[@"sample_start"] longLongValue] == offset, @"Incorrect start");
            pauses += [meta[@"pause_samples"] longLongValue];
            offset += chunk.sampleCount;
            require([meta[@"sample_end"] longLongValue] == offset, @"Incorrect end");
            for (NSString *key in @[@"ovr",@"arkit",@"live2d"]) {
                NSArray *events = meta[@"alignment"][key][@"events"];
                require([events.lastObject[0] longLongValue] == offset, @"Incorrect profile endpoint");
            }
            [dialogue appendData:chunk.pcmFloat32Data];
            return YES;
        } error:&error], error.localizedDescription);
        require(pauses == 2402, @"Wrong inter-chain pause");
        timed.groupSpeak = YES;
        timed.text = @"[scylla] Hello world. [ink:fr] Bonjour, merci.";
        NSMutableData *group = [NSMutableData data];
        require([runtime synthesizeRequest:timed chunkStarted:nil audioChunk:^BOOL(SBScyllasBandAudioChunk *chunk) {
            [group appendData:chunk.pcmFloat32Data]; return YES;
        } error:&error], error.localizedDescription);
        require([group isEqualToData:dialogue], @"Tagged/record PCM mismatch");
        require(![runtime synthesizeRequest:timed chunkStarted:nil audioChunk:^BOOL(SBScyllasBandAudioChunk *chunk) { return NO; } error:&error] &&
            error.code == SBScyllasBandErrorCancelled, @"Cancellation failed");
        NSLog(@"Apple alignment probe passed; %lld samples", offset);
    }
}
