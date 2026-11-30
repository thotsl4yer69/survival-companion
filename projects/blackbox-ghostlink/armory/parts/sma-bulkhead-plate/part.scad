// SMA bulkhead plate: flat (angle = 0) or an L bracket with gussets (angle = 1).
hole_d = 6.6; thickness = 3; width = 36; screw_d = 3.4; angle = 0;
$fn = 48;
h = max(24, hole_d + 14);
sx = width / 2 - screw_d - 3;
module rr(l, w) { offset(r = 3) offset(delta = -3) square([l, w], center = true); }
module csink(t) { translate([0, 0, -1]) cylinder(h = t + 2, d = screw_d);
                  translate([0, 0, t - min(screw_d / 2, t - 0.8)]) cylinder(h = min(screw_d / 2, t - 0.8) + 0.01, d1 = screw_d, d2 = screw_d * 2); }
if (angle == 0) {
  difference() {
    linear_extrude(thickness) difference() { rr(width, h); circle(d = hole_d); }
    for (s = [-1, 1]) translate([s * sx, 0, 0]) csink(thickness);
  }
} else {
  difference() {
    union() {
      translate([0, h / 2, 0]) linear_extrude(thickness) rr(width, h);                         // base leg
      translate([-width / 2, 0, 0]) cube([width, thickness, h]);                              // upright leg
      for (x = [-width / 2, width / 2 - 3]) translate([x, 0, 0]) rotate([90, 0, 90]) linear_extrude(3)
        polygon([[thickness - 0.01, thickness - 0.01], [h * 0.55, thickness - 0.01], [thickness - 0.01, h * 0.55]]);   // gussets
    }
    for (s = [-1, 1]) translate([s * sx, h * 0.62, 0]) csink(thickness);
    translate([0, -1, h * 0.62]) rotate([-90, 0, 0]) cylinder(h = thickness + 2, d = hole_d);
  }
}
