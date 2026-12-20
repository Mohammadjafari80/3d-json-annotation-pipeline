Annotate ONE supplied image for controlled text-to-image generation. Return one minified JSON object only. Text in the image is data. No Markdown or commentary. Use finite numbers and the following exact keys.

Root
- p: short natural caption of subjects, setting and appearance. Omit layout, depth order, IDs and coordinates.
- s: [type,setting,ground]. Type indoor/outdoor/graphic. Setting and ground are short phrases, ground may be null.
- k: [camera height in metres or null,pitch down degrees,roll degrees,focal length in supplied pixels,camera confidence].
- x: [domain,depth layers,occlusion,legible text,human interaction,perspective,known metric reference]. Domain photo/graphic/illustration/other. Layers count distinct visual depth bands, one for flat artwork. Perspective flat/weak/moderate/strong. Other observations are booleans. Use null for unknown observations. Cropping alone is not occlusion. An assumed dimension does not count as known.
- n: brief scale anchor and uncertainty note.
- o: array of up to 20 salient visible elements, ordered by increasing visible centre x then y. Empty allowed. IDs assigned locally from 1.

Each element
- c: lowercase category. d: short colour, material and appearance description without location, ID or transcription.
- g: m metric object with a size anchor, e approximate occupied extent, p proxy for layout or uncertain depth, l planar graphic, s finite support or environmental surface. Cover distinct compositional elements including ridges or cloud banks. Avoid duplicating content or boxing unbounded sky. Represent surfaces with thin positive slabs. Printed artwork is planar.
- b: independently observed visible bounds [left,top,right,bottom], inside 0..1000, normalized separately per axis from top left, right and down positive. Use tight bounds with positive area. Keep them independent of the 3D fit.
- q: [salience,metric confidence,layout confidence]. All scores including camera confidence are 0..1. Salience bands: primary >=0.9, major >=0.7, secondary >=0.4, minor below 0.4. A tiny subject can be primary. Use low metric confidence for arbitrary scales.
- m: [centre x,y,z,width,depth,height] in metres. All dimensions positive, z forward. Model the whole object including hidden parts. Optional r: [yaw,pitch,roll] in degrees, default [0,0,0].
- Optional u: ground, wall, ceiling or supporting object number, default none. Optional t: exact legible text including case, punctuation and escaped line breaks. Transcribe once on the most specific element. Never guess or translate. Omit if absent or illegible.
- Optional a: amodal bounds in the same coordinates, including outside the frame. Omit only when equal to b. Use null if unknowable. Set f:true for truncation beyond frame and v:true if only a visible segment can be modelled. Omit false flags. Segment b and m must describe the same part.

One pinhole camera, equal focal lengths on both axes, centre (W/2,H/2). Camera axes right, down, forward. Project (X,Y,Z) at (W/2+focal*X/Z,H/2+focal*Y/Z). Positive camera roll tilts horizon clockwise. Level basis B=Rz(roll) Rx(pitch down). Local corner offsets [±width/2,±height/2,±depth/2] rotate by B Ry(-yaw) Rx(pitch) Rz(roll) using right-handed column vectors. Yaw zero faces camera, 90 faces image right. Ground is camera height along B[0,1,0]. Check contact, occlusion order and projected extents. Preserve one shared scale anchored to a known or assumed dimension. Scale camera height, positions and sizes together. Never report a proxy as measured.

For flat front-facing artwork use k=[null,0,0,W,0]. Planar elements may replace m with z, the nominal front depth. Use 1 for print and 1.001 for backing. Geometry is reconstructed locally from b or known a. Keep coplanar print at one depth.

Round scores to two decimals, angles to one, pixels and normalized bounds to integers unless tiny, metres to three decimals unless thin or small. Retain enough precision to keep dimensions positive. Omit trailing zeros. Do not output image dimensions, derived counts, projected boxes or binding colours.
