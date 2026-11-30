// Antenna mast clamp v2: V-groove saddle (fits many pole sizes), cable-tie tunnels, tapered stiffening rib,
// a thick boss round the SMA hole for the nut, and two screw holes for flat mounting.
pole_d = 25; sma_d = 6.6; standoff = 40; thickness = 6;
$fn = 64;
t = thickness;
w = 24;                                   // width along the pole
sad_l = max(pole_d * 0.9, 18);            // saddle length across the pole
groove = pole_d * 0.3;                    // V depth
sad_h = t + groove;
arm_l = standoff + 12;
total = sad_l + arm_l;
boss_d = min(sma_d + 10, w);
a = min(pole_d * 0.45, sad_l / 2 - 1.5);  // half-width of the V
difference() {
  union() {
    cube([sad_l, w, sad_h]);                                       // saddle block
    translate([sad_l - 0.01, 0, 0]) cube([arm_l, w, t]);           // arm
    translate([0, w / 2 + 2.5, 0]) rotate([90, 0, 0]) linear_extrude(5)
      polygon([[0, 0], [total - 6, 0], [total - 6, t + 0.01], [sad_l, sad_h], [0, sad_h]]);     // tapered rib
    translate([sad_l + standoff, w / 2, 0]) cylinder(h = t + 2, d = boss_d);                   // nut boss
  }
  translate([sad_l / 2, -1, sad_h]) rotate([-90, 0, 0]) linear_extrude(w + 2)
    polygon([[-a, -3], [a, -3], [a, 0], [0, groove], [-a, 0]]);                                  // V-groove
  for (y = [2.5, w - 6.5]) translate([-1, y, max(1.2, t * 0.25)]) cube([sad_l + 2, 4, 2]);     // tie tunnels
  translate([sad_l + standoff, w / 2, -1]) cylinder(h = t + 4, d = sma_d);                     // SMA hole
  for (y = [4.5, w - 4.5]) translate([sad_l + 7, y, -1]) cylinder(h = t + 2, d = 3.6);          // screw holes
}
