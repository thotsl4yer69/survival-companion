// Wall hook, modelled lying on its side: profile (plate, arm, tip, gusset) extruded by the width.
reach = 30; width = 20; thickness = 6; screw_d = 4;
$fn = 48;
t = thickness;
H = reach * 1.6 + 30;
tip = reach * 0.45 + t;
module profile() { offset(r = 1.2) offset(delta = -1.2) union() {
  square([t, H]);
  square([reach + t, t]);
  hull() { translate([reach, 0]) square([t, 1]); translate([reach + t / 2, tip]) circle(d = t); }
  polygon([[t - 0.01, t - 0.01], [t + reach * 0.4, t - 0.01], [t - 0.01, t + reach * 0.5]]);
} }
cs = min(screw_d / 2 + 0.2, t - 1.5);
difference() {
  linear_extrude(width) profile();
  for (y = [H - 9, H * 0.55]) translate([-1, y, width / 2]) rotate([0, 90, 0]) {
    cylinder(h = t + 2, d = screw_d + 0.4);
    translate([0, 0, t + 1 - cs]) cylinder(h = cs + 0.01, d1 = screw_d + 0.4, d2 = screw_d + 0.4 + 2 * cs);
  }
}
