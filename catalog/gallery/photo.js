// macOS Image I/O exports decoded pixels rather than copying a file based on its suffix.
ObjC.import("ImageIO");
ObjC.import("Foundation");

function run([input, output]) {
  const source = $.CGImageSourceCreateWithURL(
    $.NSURL.fileURLWithPath(input),
    null,
  );
  const types = [
    "public.jpeg",
    "public.png",
    "org.webmproject.webp",
    "com.compuserve.gif",
    "public.avif",
  ];
  if (
    !source ||
    !types.includes(
      ObjC.unwrap(ObjC.castRefToObject($.CGImageSourceGetType(source))),
    )
  ) {
    throw Error("The cached file is not a supported photo");
  }
  const pixels = $.CGImageSourceCreateThumbnailAtIndex(
    source,
    0,
    $({
      kCGImageSourceCreateThumbnailFromImageAlways: true,
      kCGImageSourceCreateThumbnailWithTransform: true,
      kCGImageSourceThumbnailMaxPixelSize: 1440,
    }),
  );
  if (!pixels) throw Error("Could not decode the photo");
  const destination = $.CGImageDestinationCreateWithURL(
    $.NSURL.fileURLWithPath(output),
    $("public.jpeg"),
    1,
    null,
  );
  $.CGImageDestinationAddImage(
    destination,
    pixels,
    $({ kCGImageDestinationLossyCompressionQuality: 0.82 }),
  );
  if (!$.CGImageDestinationFinalize(destination))
    throw Error("Could not save the gallery photo");
}
