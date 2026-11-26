// Snap clip: C ring (opening 75% of the diameter) on a base plate with a screw hole.
pipe_d = 20; width = 12; screw_d = 4;
$fn = 72;
wall = 2.4;
base_l = pipe_d + 4 * screw_d + 8;
base_t = 3;
module profile() {
  difference() {
    union() {
      translate([-base_l / 2, 0]) square([base_l, base_t]);
      translate([0, base_t + pipe_d / 2]) circle(d = pipe_d + 2 * wall);
    }
    translate([0, base_t + pipe_d / 2]) circle(d = pipe_d);
    translate([-pipe_d * 0.375, base_t + pipe_d / 2 + pipe_d * 0.15]) square([pipe_d * 0.75, pipe_d]);
  }
}
difference() {
  linear_extrude(height = width) profile();
  for (s = [-1, 1]) translate([s * (base_l / 2 - screw_d - 2), -1, width / 2]) rotate([-90, 0, 0]) cylinder(h = base_t + 2, d = screw_d + 0.4);
}
