import com.onthegomap.planetiler.FeatureCollector;
import com.onthegomap.planetiler.FeatureMerge;
import com.onthegomap.planetiler.Planetiler;
import com.onthegomap.planetiler.Profile;
import com.onthegomap.planetiler.VectorTile;
import com.onthegomap.planetiler.config.Arguments;
import com.onthegomap.planetiler.geo.GeometryException;
import com.onthegomap.planetiler.reader.SourceFeature;
import com.onthegomap.planetiler.reader.osm.OsmElement;
import com.onthegomap.planetiler.reader.osm.OsmRelationInfo;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * De kaart van Navi45: alleen wat de app tekent, zodat het bestand klein blijft.
 *
 * <pre>
 * laag      soort (k)                                                overig
 * groen     bos park gras veld zand werk wonen
 * water     - (vlakken en lijnen)
 * gebouwen  -                                                        h: hoogte in meters, als die bekend is
 * wegen     snel groot tert klein service pad spoor pont             naam, ref, tunnel
 * grens     -
 * plaatsen  stad dorp wijk                                           naam, inw: inwoners
 * </pre>
 *
 * Draaien: java -cp planetiler.jar Kaart.java --osm=kaart.osm.pbf --zee=water-polygons-split-3857.zip --output=nl.pmtiles
 */
public class Kaart implements Profile {
  private static final int DETAIL = 14;

  private static final Map<String, String> GREEN = Map.ofEntries(
    Map.entry("landuse=forest", "bos"), Map.entry("natural=wood", "bos"),
    Map.entry("leisure=park", "park"), Map.entry("leisure=garden", "park"), Map.entry("leisure=golf_course", "park"),
    Map.entry("leisure=pitch", "park"), Map.entry("leisure=nature_reserve", ""), Map.entry("landuse=cemetery", "park"),
    Map.entry("landuse=recreation_ground", "park"), Map.entry("landuse=allotments", "park"),
    Map.entry("landuse=village_green", "park"), Map.entry("landuse=grass", "gras"), Map.entry("natural=scrub", "gras"),
    Map.entry("natural=heath", "gras"), Map.entry("natural=grassland", "gras"), Map.entry("natural=wetland", "gras"),
    Map.entry("landuse=meadow", "veld"), Map.entry("landuse=farmland", "veld"), Map.entry("landuse=orchard", "veld"),
    Map.entry("landuse=vineyard", "veld"), Map.entry("landuse=greenhouse_horticulture", "veld"),
    Map.entry("natural=beach", "zand"), Map.entry("natural=sand", "zand"), Map.entry("natural=dune", "zand"),
    Map.entry("landuse=industrial", "werk"), Map.entry("landuse=commercial", "werk"), Map.entry("landuse=retail", "werk"),
    Map.entry("amenity=school", "werk"), Map.entry("amenity=university", "werk"), Map.entry("amenity=hospital", "werk"),
    Map.entry("landuse=residential", "wonen"));

  /** Soort weg en vanaf welk zoomniveau hij in de kaart zit. */
  private record Road(String kind, int minZoom) {}

  private static final Map<String, Road> ROADS = Map.ofEntries(
    Map.entry("motorway", new Road("snel", 5)), Map.entry("motorway_link", new Road("snel", 10)),
    Map.entry("trunk", new Road("snel", 6)), Map.entry("trunk_link", new Road("snel", 10)),
    Map.entry("primary", new Road("groot", 8)), Map.entry("primary_link", new Road("groot", 11)),
    Map.entry("secondary", new Road("groot", 9)), Map.entry("secondary_link", new Road("groot", 12)),
    Map.entry("tertiary", new Road("tert", 11)), Map.entry("tertiary_link", new Road("tert", 13)),
    Map.entry("unclassified", new Road("klein", 12)), Map.entry("residential", new Road("klein", 12)),
    Map.entry("living_street", new Road("klein", 12)), Map.entry("pedestrian", new Road("klein", 13)),
    Map.entry("busway", new Road("service", 13)), Map.entry("service", new Road("service", 14)),
    Map.entry("track", new Road("service", 14)),
    Map.entry("cycleway", new Road("pad", 14)), Map.entry("footway", new Road("pad", 14)),
    Map.entry("path", new Road("pad", 14)), Map.entry("bridleway", new Road("pad", 14)));

  private record Border(long id) implements OsmRelationInfo {}

  @Override
  public List<OsmRelationInfo> preprocessOsmRelation(OsmElement.Relation relation) {
    return relation.hasTag("boundary", "administrative") && relation.hasTag("admin_level", "2")
      ? List.of(new Border(relation.id())) : null;
  }

  @Override
  public void processFeature(SourceFeature source, FeatureCollector features) {
    if (source.getSource().equals("zee")) {
      features.polygon("water").setMinZoom(0).setBufferPixels(4);
      return;
    }
    if (source.isPoint()) {
      place(source, features);
      return;
    }
    if (source.canBeLine()) {
      road(source, features);
      if (!source.relationInfo(Border.class).isEmpty() && !source.hasTag("maritime", "yes")) {
        features.line("grens").setMinZoom(3).setMinPixelSize(0);
      }
      if (source.hasTag("waterway", "river", "canal") && !underground(source)) {
        features.line("water").setMinZoom(source.hasTag("waterway", "river") ? 9 : 11).setMinPixelSize(4);
      } else if (source.hasTag("waterway", "stream", "ditch", "drain") && !underground(source)) {
        features.line("water").setMinZoom(DETAIL).setMinPixelSize(8);
      }
    }
    if (source.canBePolygon()) {
      area(source, features);
    }
  }

  private static boolean underground(SourceFeature source) {
    return source.hasTag("tunnel") && !source.hasTag("tunnel", "no") || source.hasTag("covered", "yes");
  }

  private static void place(SourceFeature source, FeatureCollector features) {
    String name = source.getString("name");
    String place = source.getString("place");
    if (name == null || place == null) {
      return;
    }
    long people = number(source.getTag("population"));
    String kind;
    int zoom;
    switch (place) {
      case "city" -> {
        kind = "stad";
        zoom = people > 500_000 ? 4 : people > 150_000 ? 6 : 7;
      }
      case "town" -> {
        kind = "stad";
        zoom = people > 50_000 ? 8 : 9;
      }
      case "village" -> {
        kind = "dorp";
        zoom = people > 5_000 ? 10 : 11;
      }
      case "hamlet" -> {
        kind = "dorp";
        zoom = 13;
      }
      case "suburb", "quarter", "neighbourhood" -> {
        kind = "wijk";
        zoom = place.equals("suburb") ? 12 : 13;
      }
      default -> {
        return;
      }
    }
    features.point("plaatsen").setMinZoom(zoom).setBufferPixels(64).setSortKey((int) -Math.min(people, 1_000_000))
      .setAttr("k", kind).setAttr("naam", name).setAttr("inw", people > 0 ? people : null);
  }

  private static void road(SourceFeature source, FeatureCollector features) {
    if (source.hasTag("railway", "rail", "light_rail", "subway", "narrow_gauge") && !underground(source)
      && !source.hasTag("service")) {
      features.line("wegen").setMinZoom(10).setMinPixelSize(0).setAttr("k", "spoor");
    }
    if (source.hasTag("route", "ferry")) {
      features.line("wegen").setMinZoom(9).setMinPixelSize(0).setAttr("k", "pont");
      return;
    }
    Road road = ROADS.get(source.getString("highway", ""));
    // Een plein is een vlak; de rand ervan is geen weg.
    if (road == null || source.hasTag("area", "yes") || source.hasTag("indoor", "yes")) {
      return;
    }
    if (source.hasTag("service", "parking_aisle", "driveway", "drive-through") || source.hasTag("footway", "sidewalk", "crossing")) {
      return;
    }
    String name = source.getString("name");
    String ref = source.getString("ref");
    features.line("wegen")
      .setMinZoom(road.minZoom)
      // Korte stukken worden eerst aan elkaar geplakt; pas daarna vallen te kleine weg.
      .setMinPixelSize(0)
      .setBufferPixels(8)
      .setSortKeyDescending(road.minZoom)
      .setAttr("k", road.kind)
      .setAttrWithMinzoom("naam", road.kind.equals("pad") ? null : name, 14)
      .setAttrWithMinzoom("ref", road.kind.equals("snel") || road.kind.equals("groot") ? shortRef(ref) : null, 7)
      .setAttrWithMinzoom("tunnel", source.hasTag("tunnel", "yes") ? 1 : null, 13);
  }

  /** Van "A 27;E 311" blijft A27 over. */
  static String shortRef(String ref) {
    if (ref == null) {
      return null;
    }
    String first = ref.split(";")[0].replace(" ", "");
    return first.length() > 7 ? null : first;
  }

  private static void area(SourceFeature source, FeatureCollector features) {
    if (source.hasTag("building") && !source.hasTag("building", "no") && !source.hasTag("location", "underground")) {
      features.polygon("gebouwen").setMinZoom(DETAIL).setMinPixelSize(0.7).setBufferPixels(2).setPixelTolerance(0.12)
        .setAttr("h", height(source));
      return;
    }
    if (source.hasTag("natural", "water") || source.hasTag("waterway", "riverbank", "dock") || source.hasTag("landuse", "reservoir")) {
      if (!underground(source)) {
        features.polygon("water").setMinZoom(5).setMinPixelSize(2).setBufferPixels(4);
      }
      return;
    }
    for (String key : List.of("natural", "landuse", "leisure", "amenity")) {
      String kind = GREEN.getOrDefault(key + "=" + source.getString(key), "");
      if (!kind.isEmpty()) {
        int zoom = Set.of("bos", "zand", "wonen").contains(kind) ? 7 : kind.equals("veld") ? 10 : 11;
        features.polygon("groen").setMinZoom(zoom).setMinPixelSize(2.5).setBufferPixels(2).setPixelTolerance(0.35).setAttr("k", kind);
        return;
      }
    }
  }

  private static Integer height(SourceFeature source) {
    double meters = decimal(source.getTag("height"));
    if (meters <= 0) {
      meters = decimal(source.getTag("building:levels")) * 3;
    }
    return meters <= 0 || meters > 500 ? null : Math.max(3, (int) Math.round(meters));
  }

  private static double decimal(Object value) {
    if (value == null) {
      return 0;
    }
    try {
      return Double.parseDouble(value.toString().replace(',', '.').replaceAll("[^0-9.].*$", ""));
    } catch (NumberFormatException e) {
      return 0;
    }
  }

  private static long number(Object value) {
    try {
      return value == null ? 0 : Long.parseLong(value.toString().replaceAll("[^0-9]", ""));
    } catch (NumberFormatException e) {
      return 0;
    }
  }

  @Override
  public List<VectorTile.Feature> postProcessLayerFeatures(String layer, int zoom, List<VectorTile.Feature> items)
    throws GeometryException {
    return switch (layer) {
      case "wegen", "grens" -> FeatureMerge.mergeLineStrings(items, zoom >= 13 ? 0 : 0.8, zoom >= 13 ? 0.15 : 0.4, 8, true);
      case "groen" -> zoom >= 14 ? FeatureMerge.mergeOverlappingPolygons(items, 1)
        : FeatureMerge.mergeNearbyPolygons(items, 2, 2, 0.4, 0.4);
      case "water" -> FeatureMerge.mergeOverlappingPolygons(items, 0.5);
      default -> items;
    };
  }

  @Override
  public String name() {
    return "Navi45";
  }

  @Override
  public String attribution() {
    return "© OpenStreetMap";
  }

  @Override
  public boolean isOverlay() {
    // Een lege tegel hoeft niet in het bestand.
    return true;
  }

  public static void main(String[] args) throws Exception {
    // --force: opnieuw draaien overschrijft het vorige bestand. Z14 is genoeg; de app vergroot dat verder.
    Arguments arguments = Arguments.fromArgs(args)
      .orElse(Arguments.of("force", "true", "maxzoom", DETAIL, "render_maxzoom", DETAIL));
    Planetiler planetiler = Planetiler.create(arguments).setProfile(new Kaart())
      .addOsmSource("osm", arguments.inputFile("osm", "OpenStreetMap-bestand", Path.of("kaart.osm.pbf")));
    if (arguments.getString("zee", "zeevlakken van osmdata.openstreetmap.de", "") instanceof String sea && !sea.isEmpty()) {
      planetiler.addShapefileSource("zee", Path.of(sea));
    }
    planetiler.overwriteOutput(arguments.file("output", "uitvoer", Path.of("kaart.pmtiles"))).run();
  }
}
