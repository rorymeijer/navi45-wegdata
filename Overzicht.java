import com.onthegomap.planetiler.FeatureCollector;
import com.onthegomap.planetiler.FeatureMerge;
import com.onthegomap.planetiler.Planetiler;
import com.onthegomap.planetiler.Profile;
import com.onthegomap.planetiler.VectorTile;
import com.onthegomap.planetiler.config.Arguments;
import com.onthegomap.planetiler.geo.GeometryException;
import com.onthegomap.planetiler.reader.SourceFeature;
import java.nio.file.Path;
import java.util.List;

/**
 * Grove kaart van Europa, voor de plekken waar geen kaart van het land is gedownload. Zit in de app zelf.
 * Dezelfde lagen als Kaart.java. Bron: Natural Earth (publiek domein), de 10m-bestanden in de map die je opgeeft.
 *
 * Draaien: java -cp planetiler.jar Overzicht.java --bron=natural-earth --output=europa.pmtiles
 */
public class Overzicht implements Profile {
  private static final int DETAIL = 7;

  @Override
  public void processFeature(SourceFeature source, FeatureCollector features) {
    switch (source.getSource()) {
      case "zee" -> features.polygon("water").setMinZoom(0).setBufferPixels(4).setPixelTolerance(0.4);
      case "meren" -> {
        if (source.canBePolygon()) {
          features.polygon("water").setMinZoom(3).setMinPixelSize(3).setPixelTolerance(0.4);
        }
      }
      case "grenzen" -> features.line("grens").setMinZoom(2).setPixelTolerance(0.4);
      case "steden" -> {
        int people = (int) Math.min(Integer.MAX_VALUE, source.getLong("POP_MAX"));
        String name = source.getString("NAME");
        if (name != null && people >= 50_000) {
          features.point("plaatsen").setMinZoom(people > 1_000_000 ? 3 : people > 400_000 ? 5 : people > 150_000 ? 6 : 7)
            .setBufferPixels(64).setSortKey(-Math.min(people, 1_000_000))
            .setAttr("k", "stad").setAttr("naam", local(name)).setAttr("inw", people);
        }
      }
      case "wegen" -> {
        if ("Major Highway".equals(source.getString("type"))) {
          features.line("wegen").setMinZoom(5).setMinPixelSize(0).setPixelTolerance(0.4).setAttr("k", "snel");
        }
      }
      default -> {
      }
    }
  }

  /** Natural Earth heeft Engelse namen; de kaarten per land de namen ter plaatse. */
  private static String local(String name) {
    return switch (name) {
      case "Brussels" -> "Bruxelles - Brussel";
      case "The Hague" -> "Den Haag";
      case "Antwerp" -> "Antwerpen";
      case "Ghent" -> "Gent";
      case "Munich" -> "München";
      case "Cologne" -> "Köln";
      case "Nuremberg" -> "Nürnberg";
      case "Hannover" -> "Hannover";
      case "Vienna" -> "Wien";
      case "Geneva" -> "Genève";
      case "Rome" -> "Roma";
      case "Milan" -> "Milano";
      case "Naples" -> "Napoli";
      case "Turin" -> "Torino";
      case "Venice" -> "Venezia";
      case "Florence" -> "Firenze";
      case "Genoa" -> "Genova";
      case "Lisbon" -> "Lisboa";
      case "Warsaw" -> "Warszawa";
      case "Copenhagen" -> "København";
      case "Prague" -> "Praha";
      case "Seville" -> "Sevilla";
      case "Göteborg", "Gothenburg" -> "Göteborg";
      default -> name;
    };
  }

  @Override
  public List<VectorTile.Feature> postProcessLayerFeatures(String layer, int zoom, List<VectorTile.Feature> items)
    throws GeometryException {
    return switch (layer) {
      case "wegen", "grens" -> FeatureMerge.mergeLineStrings(items, 1, 0.4, 4, true);
      case "water" -> FeatureMerge.mergeOverlappingPolygons(items, 1);
      default -> items;
    };
  }

  @Override
  public String name() {
    return "Navi45 overzicht";
  }

  @Override
  public boolean isOverlay() {
    return true;
  }

  public static void main(String[] args) throws Exception {
    Arguments arguments = Arguments.fromArgs(args).orElse(
      Arguments.of("force", "true", "maxzoom", DETAIL, "render_maxzoom", DETAIL, "bounds", "-32,27,46,72"));
    Path source = arguments.file("bron", "map met de bestanden van Natural Earth", Path.of("natural-earth"));
    Planetiler.create(arguments).setProfile(new Overzicht())
      .addShapefileSource("EPSG:4326", "zee", source.resolve("ne_10m_ocean.shp"))
      .addShapefileSource("EPSG:4326", "meren", source.resolve("ne_10m_lakes.shp"))
      .addShapefileSource("EPSG:4326", "grenzen", source.resolve("ne_10m_admin_0_boundary_lines_land.shp"))
      .addShapefileSource("EPSG:4326", "steden", source.resolve("ne_10m_populated_places.shp"))
      .addShapefileSource("EPSG:4326", "wegen", source.resolve("ne_10m_roads.shp"))
      .overwriteOutput(arguments.file("output", "uitvoer", Path.of("europa.pmtiles")))
      .run();
  }
}
