// Hose barb coupler: barbed tail for hose A at the bottom, collar, barbed tail for hose B on top.
hose_a = 12; hose_b = 12; barbs = 3; wall = 1.6;
$fn = 64;
seg = 6;                                  // length of one barb
collar_h = 4;
bore_a = max(hose_a - 2 * wall, 2);
bore_b = max(hose_b - 2 * wall, 2);
la = barbs * seg; lb = barbs * seg;
collar_d = max(hose_a, hose_b) * 1.15 + 4;
module tail(d, n, up) {                    // up=true: tip at the top
  for (i = [0 : n - 1]) translate([0, 0, i * seg - 0.01])
    cylinder(h = seg + 0.02, d1 = up ? d * 1.12 : d * 0.9, d2 = up ? d * 0.9 : d * 1.12);
}
difference() {
  union() {
    tail(hose_a, barbs, false);
    translate([0, 0, la - 0.01]) cylinder(h = collar_h + 0.02, d = collar_d);
    translate([0, 0, la + collar_h]) tail(hose_b, barbs, true);
  }
  translate([0, 0, -1]) cylinder(h = la + collar_h / 2 + 1, d = bore_a);
  translate([0, 0, la + collar_h / 2 - 0.01]) cylinder(h = lb + collar_h / 2 + 1, d = bore_b);
  translate([0, 0, la + collar_h / 2 - 0.6]) cylinder(h = 1.2, d1 = bore_a, d2 = bore_b);
}
