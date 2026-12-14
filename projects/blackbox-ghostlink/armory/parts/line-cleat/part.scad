// Horn cleat, modelled lying on its side: profile (base, post, horns) extruded by the width.
length = 80; line_d = 6; width = 12;
$fn = 40;
L = length;
base_t = 5;
gap = line_d * 1.2;
horn_t = max(5, line_d * 0.8);
post_w = max(12, L * 0.18);
hx = L * 0.42 - 6;
module profile() { offset(r = -1.5) offset(delta = 1.5) union() {
  translate([-L * 0.42, 0]) square([L * 0.84, base_t]);
  translate([-post_w / 2, base_t - 0.01]) square([post_w, gap + 0.02]);
  hull() {
    translate([-L / 2 + horn_t / 2, base_t + gap + horn_t / 2]) circle(d = horn_t);
    translate([L / 2 - horn_t / 2, base_t + gap + horn_t / 2]) circle(d = horn_t);
    translate([-post_w / 2, base_t + gap]) square([post_w, horn_t]);
  }
} }
difference() {
  linear_extrude(width) profile();
  for (x = [-hx, hx]) translate([x, -1, width / 2]) rotate([-90, 0, 0]) {
    cylinder(h = base_t + gap + horn_t + 2, d = 4.2);
    translate([0, 0, base_t + 1 + 0.6]) cylinder(h = gap + horn_t + 2, d = 8.6);         // driver clearance through the horn
    translate([0, 0, base_t + 1 - 2]) cylinder(h = 2.01, d1 = 4.2, d2 = 8.2);            // countersink
  }
}
