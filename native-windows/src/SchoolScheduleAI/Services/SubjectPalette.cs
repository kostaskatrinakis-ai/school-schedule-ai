using Avalonia.Media;
using Avalonia.Platform;
using System.Text;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Services;
public sealed record SubjectAppearance(Color Surface,Color Accent,Color Foreground,string Cue,string Glyph);
public static class SubjectPalette
{
    private static readonly JsonObject Catalog=Load();
    private static JsonObject Load(){using var stream=AssetLoader.Open(new Uri("avares://SchoolScheduleAI/Assets/subject-colors-v1.json"));using var reader=new StreamReader(stream);return JsonNode.Parse(reader.ReadToEnd())!.AsObject();}
    public static SubjectAppearance Get(string id,string name,bool dark)
    {
        id=id.Trim().Normalize(NormalizationForm.FormC);
        var key=id.Length==0?"name:"+name.Trim().Normalize(NormalizationForm.FormC).ToLowerInvariant():id;
        ulong hash=14695981039346656037;foreach(var b in Encoding.UTF8.GetBytes(key)){hash^=b;hash=unchecked(hash*1099511628211);}
        var known=Catalog["subjects"]?[id.ToUpperInvariant()];
        var slot=known?["slot"]?.GetValue<int>();
        var color=slot is int n?Color.Parse("#"+Catalog["slots"]![n]):Generate(hash);
        var symbol=Catalog["symbols"]![slot is int s?s%8:(int)((hash>>8)%8)]!;
        var cue=known?["cue"]?.ToString()??Cue(hash);
        var fg=Color.Parse(dark?"#F8FAFD":"#182230");
        var surface=Mix(color,Color.Parse(dark?"#131A24":"#FFFFFF"),dark ? 0.64 : 0.72);
        surface=Contrast(surface,fg,dark?Colors.Black:Colors.White,7);
        var accent=Contrast(color,surface,dark?Colors.White:Colors.Black,4.5);
        return new(surface,accent,fg,cue,symbol["glyph"]!.ToString());
    }
    private static string Cue(ulong value){const string alphabet="23456789ABCDEFGHJKLMNPQRSTUVWXYZ";var letters=new char[5];for(var i=4;i>=0;i--){letters[i]=alphabet[(int)(value%(ulong)alphabet.Length)];value/=(ulong)alphabet.Length;}return new(letters);}
    private static Color Generate(ulong h)
    {
        var v=unchecked((h^(h>>30))*0xBF58476D1CE4E5B9);v=unchecked((v^(v>>27))*0x94D049BB133111EB);v^=v>>31;
        double hue=((v>>24)&0xFFFFFF)/16777216d,s=.50+.35*((v>>48)&255)/255d,l=.35+.30*((v>>56)&255)/255d;
        var c=(1-Math.Abs(2*l-1))*s;var p=hue*6;var x=c*(1-Math.Abs(p%2-1));
        var (r,g,b)=(int)p switch{0=>(c,x,0d),1=>(x,c,0d),2=>(0d,c,x),3=>(0d,x,c),4=>(x,0d,c),_=>(c,0d,x)};
        var m=l-c/2;return Color.FromRgb(Byte(r+m),Byte(g+m),Byte(b+m));
    }
    private static byte Byte(double d)=>(byte)Math.Clamp(Math.Floor(d*255+.5),0,255);
    private static Color Mix(Color a,Color b,double t)=>Color.FromRgb((byte)Math.Floor(a.R*(1-t)+b.R*t+.5),(byte)Math.Floor(a.G*(1-t)+b.G*t+.5),(byte)Math.Floor(a.B*(1-t)+b.B*t+.5));
    private static double L(Color c){static double V(byte b){var d=b/255d;return d<=.04045?d/12.92:Math.Pow((d+.055)/1.055,2.4);}return .2126*V(c.R)+.7152*V(c.G)+.0722*V(c.B);}
    private static Color Contrast(Color c,Color bg,Color toward,double minimum){for(var i=0;i<=100;i++){var mixed=Mix(c,toward,i/100d);var a=L(mixed);var b=L(bg);if((Math.Max(a,b)+.05)/(Math.Min(a,b)+.05)>=minimum)return mixed;}return toward;}
}
