// Decode with the system image codecs. Reserve zero for a failed call.
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc != 2) return 1;
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)argv[1], strlen(argv[1]), false);
    CGImageSourceRef src = CGImageSourceCreateWithURL(url, NULL);
    if (!src) return 1;
    CGImageRef image = CGImageSourceCreateImageAtIndex(src, 0, NULL);
    if (!image) return 1;
    unsigned char pixels[64*48];
    memset(pixels, 255, sizeof pixels);
    CGContextRef ctx = CGBitmapContextCreate(pixels, 64, 48, 8, 64, CGColorSpaceCreateDeviceGray(), kCGImageAlphaNone);
    CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
    CGContextDrawImage(ctx, CGRectMake(0,0,64,48), image);
    for (size_t i=0; i<sizeof pixels; ++i) putchar(26 + pixels[i]*229/255);
}
