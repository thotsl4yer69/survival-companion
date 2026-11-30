// Tent stake v2: blade with a tapered centre ridge, a thicker rounded head with a pull hole, and a cord hook notch.
length = 170; width = 14; thickness = 5;
$fn = 40;
ridge_h = thickness * 1.7;
head_t = thickness * 1.4;
module outline() {
  polygon([[0, -width / 2], [length - width * 1.5, -width / 2], [length, 0], [length - width * 1.5, width / 2], [0, width / 2]]);
}
difference() {
  union() {
    linear_extrude(height = thickness) outline();
    hull() {                                                         // ridge: full height at the head, low at the tip
      translate([0, -thickness / 2, 0]) cube([1, thickness, ridge_h]);
      translate([length - width * 1.7, -thickness * 0.3, 0]) cube([1, thickness * 0.6, thickness * 1.05]);
    }
    hull() for (y = [-1, 1]) translate([0, y * (width / 2 + 1), 0]) cylinder(h = head_t, d = 12);   // head
  }
  translate([0, 0, -1]) cylinder(h = head_t + 2, d = 5);              // pull hole
  translate([18, width / 2 - 3.5, -1]) cube([10, 4.5, ridge_h + 2]);   // cord hook notch
  translate([18, width / 2 - 6.5, -1]) cube([4, 4, ridge_h + 2]);
}
