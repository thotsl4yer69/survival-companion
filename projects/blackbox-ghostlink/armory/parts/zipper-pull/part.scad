// Zipper pull: teardrop with a hole and grip bites.
length = 30; hole_d = 3; thickness = 3;
$fn = 40;
w = max(hole_d + 5, 8);
far = max(length - w / 2 - w * 0.65, w * 0.9);
linear_extrude(thickness) difference() {
  hull() { circle(d = w); translate([far, 0]) circle(d = w * 1.3); }
  circle(d = hole_d);
  for (i = [0 : 2], s = [-1, 1]) translate([far - i * 2.6, s * w * 0.66]) circle(d = 1.8);
}
