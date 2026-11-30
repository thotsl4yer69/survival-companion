// H winder with rounded notches, an end-pinch slot and a hanging hole.
length = 120; width = 60; thickness = 5;
$fn = 40;
notch = width * 0.34;
depth = length * 0.22;
r = min(6, width / 6);
linear_extrude(thickness) difference() {
  offset(r = r) offset(delta = -r) square([length, width], center = true);
  for (s = [-1, 1]) translate([s * length / 2, 0]) offset(r = notch * 0.3) offset(delta = -notch * 0.3) square([2 * depth, notch], center = true);
  translate([length * 0.18, width / 2 + 0.5]) rotate(-60) translate([0, -0.8]) square([width * 0.28, 1.6]);   // pinch slot
  circle(d = min(8, width * 0.2));
}
