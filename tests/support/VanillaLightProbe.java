/*
 * Replay the pinned Java 1.20.1 light engine on in-memory, populated ProtoChunks.
 * Input: size X Y Z margin; then block X Y Z STATE and sample X Y Z rows (TSV).
 * Output: sample coordinates followed by raw sky and block light.
 */
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.lang.reflect.Array;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

class VanillaLightProbe {
    private static final int MIN_Y = -16;
    private record Position(int x, int y, int z) {}
    private record Chunk(int x, int z) {}

    public static void main(String[] args) throws Exception {
        PrintStream out = System.out;
        Class.forName("aa").getMethod("a").invoke(null); // SharedConstants.tryDetectVersion
        Class.forName("acs").getMethod("a").invoke(null); // Bootstrap.bootStrap

        Class<?> posType = Class.forName("gu");
        Class<?> chunkPosType = Class.forName("clt");
        Class<?> heightType = Class.forName("cmo");
        Class<?> stateType = Class.forName("dcb");
        Class<?> getterType = Class.forName("cls");
        Class<?> protoType = Class.forName("des");
        Class<?> registryType = Class.forName("hr");
        Class<?> upgradeType = Class.forName("dev");
        var pos = posType.getConstructor(int.class, int.class, int.class);
        var chunkPos = chunkPosType.getConstructor(int.class, int.class);
        var constructChunk = protoType.getConstructor(chunkPosType, upgradeType, heightType,
                                                        registryType, Class.forName("din"));
        Object emptyUpgrade = upgradeType.getField("a").get(null);
        Object biomes = plainsRegistry();
        var setBlock = protoType.getMethod("a", posType, stateType, boolean.class);
        var blockAt = getterType.getMethod("a_", posType);
        var fluidOf = stateType.getMethod("u");
        var getX = posType.getMethod("u");
        var getZ = posType.getMethod("w");

        Object registry = Class.forName("jb").getField("f").get(null);
        Object lookup = registryType.getMethod("p").invoke(registry);
        var parse = Class.forName("fg").getMethod("a", Class.forName("hg"), String.class, boolean.class);
        var readState = Class.forName("fg$a").getMethod("a");
        Object air = parseState(parse, readState, lookup, "minecraft:air");
        Object stone = parseState(parse, readState, lookup, "minecraft:stone");

        var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        String header = input.readLine();
        if (header == null) throw new IllegalArgumentException("Missing world envelope");
        String[] size = header.split("\t", -1);
        if (size.length != 5 || !size[0].equals("size")) throw new IllegalArgumentException("Expected world envelope");
        int width = Integer.parseInt(size[1]), height = Integer.parseInt(size[2]);
        int depth = Integer.parseInt(size[3]), margin = Integer.parseInt(size[4]);
        if (width < 1 || depth < 1 || width > 64 || depth > 64 || height < 1 || height > 64
                || margin < 1 || margin > 3) {
            throw new IllegalArgumentException("World or surrounding chunk margin is out of scope");
        }
        int topY = Math.floorDiv(height + 15, 16) * 16 + 16;
        Object heights = heightType.getMethod("e", int.class, int.class).invoke(null, MIN_Y, topY-MIN_Y);
        Map<Chunk,Object> chunks = new LinkedHashMap<>();
        int east = Math.floorDiv(width-1,16), south = Math.floorDiv(depth-1,16);
        for (int cz = -margin; cz <= south+margin; cz++) {
            for (int cx = -margin; cx <= east+margin; cx++) {
                Object chunk = constructChunk.newInstance(chunkPos.newInstance(cx,cz),emptyUpgrade,heights,biomes,null);
                chunks.put(new Chunk(cx,cz),chunk);
                for (int dz = 0; dz < 16; dz++) {
                    for (int dx = 0; dx < 16; dx++) {
                        setBlock.invoke(chunk,pos.newInstance(cx*16+dx,-1,cz*16+dz),stone,false);
                    }
                }
            }
        }
        Map<String,Object> palette = new HashMap<>();
        List<Position> samples = new ArrayList<>();
        for (String line; (line = input.readLine()) != null;) {
            String[] row = line.split("\t", -1);
            if (row.length < 4) throw new IllegalArgumentException("Expected block or sample row");
            Position p = new Position(Integer.parseInt(row[1]),Integer.parseInt(row[2]),Integer.parseInt(row[3]));
            Object chunk = chunks.get(chunkAt(p.x,p.z));
            if (chunk == null || p.y < MIN_Y || p.y >= topY) throw new IllegalArgumentException("Position outside loaded chunks: " + p);
            if (row[0].equals("sample") && row.length==4) {
                samples.add(p);
            } else if (row[0].equals("block") && row.length==5) {
                if (p.x < 0 || p.x >= width || p.y < 0 || p.y >= height || p.z < 0 || p.z >= depth) {
                    throw new IllegalArgumentException("Block outside source volume: " + p);
                }
                if (!palette.containsKey(row[4])) palette.put(row[4],parseState(parse,readState,lookup,row[4]));
                setBlock.invoke(chunk,pos.newInstance(p.x,p.y,p.z),palette.get(row[4]),false);
            } else {
                throw new IllegalArgumentException("Unknown input row");
            }
        }

        Object level = Proxy.newProxyInstance(getterType.getClassLoader(), new Class<?>[] {getterType},
            (proxy, method, parameters) -> switch (method.getName()) {
                case "a_", "b_" -> {
                    Object p = parameters[0];
                    Chunk key = chunkAt((int)getX.invoke(p),(int)getZ.invoke(p));
                    Object chunk = chunks.get(key);
                    Object value = chunk == null ? air : blockAt.invoke(chunk,p);
                    yield method.getName().equals("a_") ? value : fluidOf.invoke(value);
                }
                case "c_" -> null;
                case "C_" -> MIN_Y;
                case "D_" -> topY - MIN_Y;
                default -> {
                    if (method.isDefault()) yield InvocationHandler.invokeDefault(proxy,method,parameters);
                    throw new UnsupportedOperationException(method.toString());
                }
            });
        Class<?> sourceType = Class.forName("del"); // LightChunkGetter
        Object source = Proxy.newProxyInstance(sourceType.getClassLoader(), new Class<?>[] {sourceType},
            (proxy,method,parameters) -> switch (method.getName()) {
                case "c" -> chunks.get(new Chunk((int)parameters[0],(int)parameters[1]));
                case "q" -> level;
                case "a" -> null; // onLightUpdate has no listeners in this fixture.
                default -> throw new UnsupportedOperationException(method.toString());
            });

        Class<?> engineType = Class.forName("dwt");
        Class<?> sectionType = Class.forName("hx");
        Object engine = engineType.getConstructor(sourceType,boolean.class,boolean.class).newInstance(source,true,true);
        var sectionsOf = protoType.getMethod("d");
        var initSources = protoType.getMethod("A");
        var sectionPos = sectionType.getMethod("a",chunkPosType,int.class);
        var sectionStatus = engineType.getMethod("a",sectionType,boolean.class);
        var sectionEmpty = Class.forName("dej").getMethod("c");
        var positionOf = protoType.getMethod("f");
        var propagate = engineType.getMethod("b",chunkPosType);
        for (Object chunk : chunks.values()) {
            initSources.invoke(chunk);
            Object sections = sectionsOf.invoke(chunk);
            Object location = positionOf.invoke(chunk);
            for (int i=0; i<Array.getLength(sections); i++) {
                if (!(boolean)sectionEmpty.invoke(Array.get(sections,i))) {
                    sectionStatus.invoke(engine,sectionPos.invoke(null,location,i+MIN_Y/16),false);
                }
            }
        }
        for (Object chunk : chunks.values()) propagate.invoke(engine,positionOf.invoke(chunk));
        var hasWork = engineType.getMethod("E_");
        var update = engineType.getMethod("a");
        for (int pass=0; (boolean)hasWork.invoke(engine); pass++) {
            if (pass>=64) throw new IllegalStateException("Light engine did not settle");
            update.invoke(engine);
        }
        Class<?> layerType = Class.forName("cmv");
        var getLayer = engineType.getMethod("a",layerType);
        Object sky = getLayer.invoke(engine,layerType.getField("a").get(null));
        Object block = getLayer.invoke(engine,layerType.getField("b").get(null));
        var getLight = Class.forName("dwr").getMethod("b",posType);
        for (Position p : samples) {
            Object point = pos.newInstance(p.x,p.y,p.z);
            out.println(p.x + "\t" + p.y + "\t" + p.z + "\t" + getLight.invoke(sky,point)
                        + "\t" + getLight.invoke(block,point));
        }
    }

    private static Chunk chunkAt(int x,int z) {
        return new Chunk(Math.floorDiv(x,16),Math.floorDiv(z,16));
    }

    private static Object parseState(Method parse, Method read, Object lookup, String name) throws Exception {
        return read.invoke(parse.invoke(null,lookup,name,false));
    }

    private static Object plainsRegistry() throws Exception {
        Class<?> keyType = Class.forName("acp");
        Object biomeKey = Class.forName("jc").getField("ap").get(null);
        Object plainsKey = Class.forName("cnr").getField("b").get(null);
        Object vanilla = Class.forName("me").getMethod("a").invoke(null);
        Object look = Class.forName("hg$b").getMethod("b",keyType).invoke(vanilla,biomeKey);
        Object holder = Class.forName("hf").getMethod("b",keyType).invoke(look,plainsKey);
        Object biome = Class.forName("he").getMethod("a").invoke(holder);
        Class<?> lifecycleType = Class.forName("com.mojang.serialization.Lifecycle");
        Object stable = lifecycleType.getMethod("stable").invoke(null);
        Class<?> mapped = Class.forName("hm");
        Object registry = mapped.getConstructor(keyType,lifecycleType).newInstance(biomeKey,stable);
        mapped.getMethod("a",keyType,Object.class,lifecycleType).invoke(registry,plainsKey,biome,stable);
        return registry;
    }
}
