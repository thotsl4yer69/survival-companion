// Pipe clip v2: C ring (mouth 72% of the diameter, chamfered lead-in) on a base with filleted roots and
// countersunk screw holes. The 2D closing (offset in, then out) rounds every inside corner.
pipe_d = 20; width = 12; screw_d = 4; wall = 2.6;
$fn = 72;
base_t = max(3.2, screw_d * 0.75);
R = pipe_d / 2 + wall;
cy = base_t + pipe_d / 2;
base_l = pipe_d + 2 * wall + 4 * screw_d + 12;
m = pipe_d * 0.72;
module solid() { offset(r = -2) offset(delta = 2) union() {
  translate([-base_l / 2, 0]) square([base_l, base_t]);
  translate([0, cy]) circle(r = R);
} }
module profile() { difference() {
  solid();
  translate([0, cy]) circle(d = pipe_d);
  polygon([[-m / 2, cy + pipe_d * 0.15], [m / 2, cy + pipe_d * 0.15], [m / 2 + wall, cy + R + 1], [-m / 2 - wall, cy + R + 1]]);
} }
cs = min(screw_d / 2, base_t - 1.2);
difference() {
  linear_extrude(height = width) profile();
  for (s = [-1, 1]) translate([s * (base_l / 2 - screw_d - 3), 0, width / 2]) rotate([-90, 0, 0]) {
    translate([0, 0, -1]) cylinder(h = base_t + 2, d = screw_d + 0.4);
    translate([0, 0, base_t - cs]) cylinder(h = cs + 0.01, d1 = screw_d + 0.4, d2 = screw_d + 0.4 + 2 * cs);
  }
}
