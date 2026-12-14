// Cable comb: snap-in slots (mouth 72% of the cable) over a base with screw lugs at each end.
cable_d = 6; count = 4; thickness = 8; screw_d = 3.5;
$fn = 40;
n = max(1, round(count));
wall = 2.2;
pitch = cable_d + wall + 1;
base_t = 3;
cy = base_t + cable_d / 2 + 0.6;
lugs = screw_d * 2 + 6;
L = n * pitch + 2 * lugs;
module profile() { difference() {
  offset(r = -1.5) offset(delta = 1.5) union() {
    square([L, base_t]);
    translate([lugs, 0]) square([n * pitch, cy]);
    for (i = [0 : n - 1]) translate([lugs + pitch * (i + 0.5), cy]) circle(d = cable_d + 2 * wall);
  }
  for (i = [0 : n - 1]) {
    translate([lugs + pitch * (i + 0.5), cy]) circle(d = cable_d + 0.3);
    translate([lugs + pitch * (i + 0.5) - cable_d * 0.36, cy + cable_d * 0.2]) square([cable_d * 0.72, cable_d]);
  }
} }
difference() {
  linear_extrude(thickness) profile();
  for (x = [lugs / 2, L - lugs / 2]) translate([x, -1, thickness / 2]) rotate([-90, 0, 0]) cylinder(h = base_t + 2, d = screw_d + 0.3);
}
