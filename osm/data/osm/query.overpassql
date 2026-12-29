[out:xml][timeout:180];
// Local map features and context within the padded Yuehai Campus bbox.
// Long-distance subway/rail alignments are intentionally excluded: they are
// irrelevant to campus navigation and otherwise drag in geometry kilometres
// beyond the map. Railway station and entrance nodes are still downloaded.
(
  node(22.528243,113.923433,22.543542,113.939867);
  way(22.528243,113.923433,22.543542,113.939867)["railway"!~"subway|light_rail|rail|construction"];
  relation(22.528243,113.923433,22.543542,113.939867)["type"!~"route|boundary|route_master"];
)->.local;
// Include every descendant so that all way node references and multipolygon
// rings are complete, and use a single union output to avoid duplicate IDs.
(
  .local;
  .local >;
);
out meta;
