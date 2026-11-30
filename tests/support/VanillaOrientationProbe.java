/* Java 1.20.1 StructureTemplate position and BlockState orientation oracle.
 * Each row starts with a unique id, then state/block/eye, quarter-turns, mirror,
 * then either the canonical state or XYZ coordinates followed by width/depth.
 */
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

class VanillaOrientationProbe {
    public static void main(String[] args) throws Exception {
        PrintStream output = System.out;
        Class.forName("aa").getMethod("a").invoke(null);
        Class.forName("acs").getMethod("a").invoke(null);
        Class<?> state = Class.forName("dcb");
        Class<?> rotation = Class.forName("cvz");
        Class<?> mirror = Class.forName("cui");
        Class<?> structure = Class.forName("dvt");
        Class<?> pos = Class.forName("gu");
        Class<?> vector = Class.forName("eei");
        var rotate = state.getMethod("a", rotation);
        var reflect = state.getMethod("a", mirror);
        var block = pos.getConstructor(int.class,int.class,int.class);
        var eye = vector.getConstructor(double.class,double.class,double.class);
        var blockTransform = structure.getMethod("a",pos,mirror,rotation,pos);
        var eyeTransform = structure.getMethod("a",vector,mirror,rotation,pos);
        var normalize = structure.getMethod("a",pos,mirror,rotation,int.class,int.class);
        var blockX = pos.getMethod("u");
        var blockY = pos.getMethod("v");
        var blockZ = pos.getMethod("w");
        var eyeX = vector.getMethod("a");
        var eyeY = vector.getMethod("b");
        var eyeZ = vector.getMethod("c");
        Object registry=Class.forName("jb").getField("f").get(null);
        Object lookup=Class.forName("hr").getMethod("p").invoke(registry);
        var parse=Class.forName("fg").getMethod("a",Class.forName("hg"),String.class,boolean.class);
        var read=Class.forName("fg$a").getMethod("a");
        Object origin=block.newInstance(0,0,0);
        Object[] turns=new Object[4];
        for(int i=0;i<turns.length;i++) turns[i]=rotation.getField(String.valueOf((char)('a'+i))).get(null);
        Map<String,Object> mirrors=Map.of("none",mirror.getField("a").get(null),
                                          "x",mirror.getField("c").get(null),
                                          "z",mirror.getField("b").get(null));
        Map<String,Object> states=new HashMap<>();
        var input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
        for(String line;(line=input.readLine())!=null;) {
            String[] row=line.split("\t",-1);
            Object turn=turns[Integer.parseInt(row[2])];
            Object flip=mirrors.get(row[3]);
            String reply;
            if(row[1].equals("state") && row.length==5) {
                if(!states.containsKey(row[4])) states.put(row[4],read.invoke(parse.invoke(null,lookup,row[4],false)));
                reply=rotate.invoke(reflect.invoke(states.get(row[4]),flip),turn).toString();
            } else if(row.length==9) {
                Object offset=normalize.invoke(null,origin,flip,turn,Integer.parseInt(row[7]),Integer.parseInt(row[8]));
                int dx=(int)blockX.invoke(offset),dz=(int)blockZ.invoke(offset);
                if(row[1].equals("block")) {
                    Object point=block.newInstance(Integer.parseInt(row[4]),Integer.parseInt(row[5]),Integer.parseInt(row[6]));
                    Object turned=blockTransform.invoke(null,point,flip,turn,origin);
                    reply=((int)blockX.invoke(turned)+dx)+"\t"+blockY.invoke(turned)+"\t"+((int)blockZ.invoke(turned)+dz);
                } else if(row[1].equals("eye")) {
                    Object point=eye.newInstance(Double.parseDouble(row[4]),Double.parseDouble(row[5]),Double.parseDouble(row[6]));
                    Object turned=eyeTransform.invoke(null,point,flip,turn,origin);
                    reply=((double)eyeX.invoke(turned)+dx)+"\t"+eyeY.invoke(turned)+"\t"+((double)eyeZ.invoke(turned)+dz);
                } else throw new IllegalArgumentException("Unknown orientation object " + row[1]);
            } else throw new IllegalArgumentException("Invalid orientation row");
            output.println(row[0]+"\t"+reply);
        }
    }
}
