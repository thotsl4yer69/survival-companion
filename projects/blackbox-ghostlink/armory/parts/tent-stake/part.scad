// Tent stake: flat blade with a central ridge, a pointed tip and a hook notch near the head.
length = 170; width = 14; thickness = 4;
ridge_h = thickness * 1.6;
module outline() {
  polygon([[0, -width / 2], [length - width * 1.5, -width / 2], [length, 0],
           [length - width * 1.5, width / 2], [0, width / 2]]);
}
difference() {
  union() {
    linear_extrude(height = thickness) outline();
    translate([0, -thickness / 2, 0]) cube([length - width * 2, thickness, ridge_h]);
    translate([0, -width / 2 - 4, 0]) cube([10, width + 8, thickness]);   // head
  }
  translate([16, width / 2 - 3.5, -1]) cube([10, 4, thickness + 2]);      // cord hook notch
  translate([16, width / 2 - 3.5 - 3, -1]) cube([4, 4, thickness + 2]);
}
