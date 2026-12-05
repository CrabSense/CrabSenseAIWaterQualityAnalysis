using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Json;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using CrabSenseBE.Api.Controllers;
using CrabSenseBE.Api.Middleware;
using CrabSenseBE.Application.Interfaces;
using CrabSenseBE.Application.Common;
using CrabSenseBE.Application.Services;
using CrabSenseBE.Domain.Entities;
using CrabSenseBE.Domain.Enums;
using CrabSenseBE.Domain.Interfaces;
using CrabSenseBE.Infrastructure.Persistence;
using CrabSenseBE.Infrastructure.Repositories;
using CrabSenseKiosk.Services.WaterBench;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.ApplicationParts;
using Microsoft.AspNetCore.Mvc.Controllers;
using Microsoft.AspNetCore.TestHost;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Configuration;
using WaterAiClient = CrabSenseBE.Api.Services.WaterAiClient;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using CrabSenseBE.Infrastructure.Services;
using Microsoft.Extensions.Options;
using Npgsql;
using SkiaSharp;
using Xunit;

namespace CrabSenseKiosk.CrossIntegration;

public sealed class WaterBenchCrossIntegrationTests
{
    private static readonly Uri Origin=new("https://water-bench-ci.test");
    private static readonly Uri BatchEndpoint=new(Origin,"/api/edge/water-bench/batch-events");
    private static readonly Uri MediaEndpoint=new(Origin,"/api/edge/water-bench/media");
    private const string Boot="0123456789abcdef",Batch="abcdef0123456789",Nh3Session="1111222233334444";
    private const string Master="000000000001",Slave="000000000002";
    private const string Secret="synthetic-kiosk-secret-only-for-ci",OtherSecret="synthetic-other-kiosk-secret-ci";
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);
    private const string AiOrigin="http://127.0.0.1:55440";
    private const string AiKey="synthetic-water-ai-api-key-ci-only-12345";
    private static IConfiguration AiConfig()=>new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string,string?>{
        ["WaterAi:BaseUrl"]=AiOrigin,["WaterAi:ApiKey"]=AiKey}).Build();
    private static bool GeometryRequired => Environment.GetEnvironmentVariable("WATER_BENCH_CI_GEOMETRY") switch
    {
        "0" => false,
        "1" => true,
        _ => throw new InvalidOperationException("Explicit geometry test mode required.")
    };
    private static ColorProtocol Protocol(string a)=>new(100,100,new(8,8,16,16),new(50,50,20,20),"G",
        a=="NO2"?300:a=="NO3"?120:600,20,5,"synthetic-ci-only",10,20,
        GeometryRequired ? new ColorGeometryPolicy(new ColorRoi(65,12,16,16)) : null);
    private static byte[] Optical(int green,int marker,bool jpeg=false,int shift=0)
    {
        using var bitmap=new SKBitmap(100,100);bitmap.Erase(new SKColor(150,150,150));
        using(var canvas=new SKCanvas(bitmap))
        using(var paint=new SKPaint{Color=new SKColor(150,(byte)green,150)})
        {canvas.DrawRect(0,0,40,40,paint);}
        // Fixed, deterministic, nonperiodic synthetic fiducial outside both optical ROIs.
        // The 4px search margin also stays disjoint from the measurement and reference.
        if(GeometryRequired)
        {
            uint seed=123456789;
            for(int y=0;y<16;y++)for(int x=0;x<16;x++)
            {
                seed ^= seed << 13;seed ^= seed >> 17;seed ^= seed << 5;
                byte level=(byte)(25+seed%205);
                bitmap.SetPixel(65+x+shift,12+y,new SKColor(level,level,level));
            }
        }
        for(int y=88;y<98;y++)for(int x=88;x<98;x++)bitmap.SetPixel(x,y,new SKColor((byte)marker,70,100));
        using var image=SKImage.FromBitmap(bitmap);
        using var data=image.Encode(jpeg?SKEncodedImageFormat.Jpeg:SKEncodedImageFormat.Png,100);
        return data.ToArray();
    }
    private static string Connection()
    {
        var raw=Environment.GetEnvironmentVariable("WATER_BENCH_CI_DB")??throw new InvalidOperationException("Dedicated CI database required.");
        var c=new NpgsqlConnectionStringBuilder(raw);
        if(c.Host!="127.0.0.1"||c.Port!=55439||c.Database!="water_bench_ci"||c.Username!="water_bench_ci")
            throw new InvalidOperationException("Refusing non-test database.");
        return c.ConnectionString;
    }
    private static string Hash(string value)=>Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value)));
    private sealed record Fixture(Guid Area,Guid OtherArea,Guid Station,Guid OtherStation,Guid Camera,
        Guid Admin,Guid Manager,Guid Staff,Guid System,Guid Outsider,Guid Kiosk,Guid SalinityMeasurement);
    private static AppUser User(UserRole role,string name)=>new(){Username=name,Email=name+"@example.invalid",FullName=name,
        PasswordHash="not-a-login-password",Role=role};
    private static async Task<Fixture> Seed(string cs,DateTimeOffset origin)
    {
        await using var db=new AppDbContext(new DbContextOptionsBuilder<AppDbContext>().UseNpgsql(cs, npgsql => { npgsql.MigrationsAssembly(typeof(AppDbContext).Assembly.FullName); npgsql.MigrationsHistoryTable("__EFMigrationsHistory", "be"); npgsql.CommandTimeout(120); }).Options);
        await db.Database.MigrateAsync();
        // The service is fresh for this job; refuse leftover test or application evidence.
        Assert.Empty(await db.WaterBenchEvidence.ToListAsync());
        var area=new FarmingArea{Code="AREA-A91",Name="CI WaterBench A"};
        var other=new FarmingArea{Code="AREA-A92",Name="CI WaterBench B"};
        var admin=User(UserRole.FarmAdministrator,"ci_admin");admin.ManagedAreas.Add(area);
        var outsider=User(UserRole.FarmAdministrator,"ci_other");outsider.ManagedAreas.Add(other);
        var manager=User(UserRole.FarmManager,"ci_manager");var staff=User(UserRole.FarmStaff,"ci_staff");
        var system=User(UserRole.SystemAdministrator,"ci_system");
        db.AddRange(area,other,admin,outsider,manager,staff,system);await db.SaveChangesAsync();
        manager.OwningFarmAdministratorId=admin.Id;staff.OwningFarmAdministratorId=admin.Id;
        db.FarmManagerAssignments.Add(new(){ManagerUserId=manager.Id,FarmingAreaId=area.Id,AssignedByUserId=admin.Id});
        db.FarmStaffAssignments.Add(new(){StaffUserId=staff.Id,ManagerUserId=manager.Id,FarmingAreaId=area.Id,AssignedByUserId=admin.Id});
        var kiosk=new FarmKiosk{Code="KIOSK-991",FarmingAreaId=area.Id,Status="Online"};
        var otherKiosk=new FarmKiosk{Code="KIOSK-992",FarmingAreaId=other.Id,Status="Online"};
        var camera=new Device{DeviceCode="CI-WB-CAMERA",DeviceType="camera",FarmingAreaId=area.Id};
        db.AddRange(kiosk,otherKiosk,camera);await db.SaveChangesAsync();
        db.AddRange(new KioskCredential{KioskId=kiosk.Id,SecretHash=Hash(Secret)},
            new KioskCredential{KioskId=otherKiosk.Id,SecretHash=Hash(OtherSecret)});
        var profiles=new[]{"NO2","NO3","NH3"}.Select(a=>new WaterColorCalibration{
            FarmingAreaId=area.Id,CameraDeviceId=camera.Id,Analyte=a,KitName=CrabSenseBE.Api.Services.WaterBatchPlanning.Kit(a),
            ReagentLot="ci-fixture",Unit=a=="NH3"?"mg/L TAN-N":"mg/L "+a,ProtocolJson=JsonSerializer.Serialize(Protocol(a),Json),CurveJson="{}",ValidationJson="{}",
            CreatedBy=admin.Id,CreatedAt=origin.UtcDateTime.AddDays(-1),ValidUntil=DateTime.UtcNow.AddDays(1)}).ToArray();
        // Real signed calibration generated by Python, never hand-fabricated tokens.
        using(var http=new HttpClient(new HttpClientHandler{AllowAutoRedirect=false}))
        {
            var ai=new WaterAiClient(http,AiConfig());
            foreach(var p in profiles)
            {
                int seconds=Protocol(p.Analyte).ReactionSeconds;
                WaterAiClient.Photo Standard(int green,int marker,decimal concentration)=>new(Guid.NewGuid(),Optical(green,marker),seconds,15,concentration);
                var fit=await ai.Fit(area.Id,camera.Id,p.Analyte,p.KitName,"ci-synthetic-not-chemical",p.Unit,p.ReagentLot,
                    Protocol(p.Analyte),new[]{Standard(150,1,0),Standard(120,2,1),Standard(90,3,2)},Standard(135,4,.5m),
                    .1m,p.ValidUntil,CancellationToken.None);
                Assert.Equal(GeometryRequired?WaterAiClient.GeometryAlgorithm:WaterAiClient.Algorithm,fit.Algorithm);
                p.AiCalibrationId=fit.Id;p.AiCalibrationToken=fit.Token;p.AiAlgorithm=fit.Algorithm;
                if(GeometryRequired && p.Analyte=="NO3")
                {
                    // Use an in-range optical value: geometry alone must reject the moved anchor.
                    var bytes=Optical(105,21,true,2);
                    using var request=new HttpRequestMessage(HttpMethod.Post,AiOrigin+"/v1/batches/analyze");
                    request.Headers.Add("x-ai-key",AiKey);
                    request.Content=JsonContent.Create(new{
                        batch_id="geometry-negative-probe",mode="manual",samples=new[]{new{
                            area_id=area.Id.ToString("D"),camera_id=camera.Id.ToString("D"),
                            analyte=p.Analyte,reagent_lot=p.ReagentLot,calibration_token=fit.Token,
                            image_b64=Convert.ToBase64String(bytes),media_id=Guid.NewGuid().ToString("D"),
                            reaction_seconds=seconds,salinity_ppt=15
                        }}});
                    using(var response=await http.SendAsync(request,CancellationToken.None))
                    {
                        Assert.Equal(HttpStatusCode.OK,response.StatusCode);
                        using var probe=JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                        Assert.Equal("failed",probe.RootElement.GetProperty("status").GetString());
                        var row=probe.RootElement.GetProperty("results")[0];
                        Assert.Equal("rejected",row.GetProperty("status").GetString());
                        Assert.Equal("camera_shift",row.GetProperty("error").GetString());
                        Assert.False(row.TryGetProperty("value",out _));
                    }
                }
                p.KitRevision="ci-synthetic-not-chemical";p.CurveJson=fit.Curve.GetRawText();p.ValidationJson=fit.Validation.GetRawText();
            }
        }
        db.AddRange(profiles);await db.SaveChangesAsync();
        var sensorDevice=new Device{DeviceCode="CI-WB-SALINITY",DeviceType="esp32",FarmingAreaId=area.Id};
        db.Devices.Add(sensorDevice);await db.SaveChangesAsync();
        var sensor=new Sensor{SensorCode="CI-SALINITY",SensorType="Salinity",Unit="ppt",FarmingAreaId=area.Id,DeviceId=sensorDevice.Id};
        db.Sensors.Add(sensor);await db.SaveChangesAsync();
        var measurement=new WaterMeasurement{SensorId=sensor.Id,Unit="ppt",Value=15,MeasuredAt=origin.AddSeconds(2).UtcDateTime,
            ReceivedAt=origin.AddSeconds(3).UtcDateTime,DataQuality="Realtime",EdgeEventKey=new string('a',64),Source="ci"};
        db.AddRange(measurement,new SensorCalibration{SensorId=sensor.Id,ActorId=admin.Id,PerformedAt=origin.AddDays(-1).UtcDateTime,
            ReferenceValue=15,ObservedValue=15,Unit="ppt",Method="synthetic-ci-only",Result="Passed"});
        await db.SaveChangesAsync();
        var station=new WaterBenchStation{KioskId=kiosk.Id,MasterHardwareId=Master,SlaveHardwareId=Slave,ConfigurationVersion=1,
            TargetsJson=JsonSerializer.Serialize(profiles.Select(p=>new CrabSenseBE.Api.Services.WaterBatchPlanning.Target(p.Analyte,p.Id)),Json),
            SampleSource="RAS_RETURN"};
        var otherStation=new WaterBenchStation{KioskId=otherKiosk.Id,MasterHardwareId="000000000003",SlaveHardwareId="000000000004"};
        db.AddRange(station,otherStation);await db.SaveChangesAsync();
        return new(area.Id,other.Id,station.Id,otherStation.Id,camera.Id,admin.Id,manager.Id,staff.Id,system.Id,outsider.Id,kiosk.Id,measurement.Id);
    }
    // Test-only identity injection; real role attributes, CurrentUserService and FarmAreaScope
    // still execute. JWT signature/issuance and the full production host are not under test.
    public sealed class CiAuth(IOptionsMonitor<AuthenticationSchemeOptions> options,ILoggerFactory logger,UrlEncoder encoder,
        IReadOnlyDictionary<Guid,UserRole> users):AuthenticationHandler<AuthenticationSchemeOptions>(options,logger,encoder)
    {
        protected override Task<AuthenticateResult> HandleAuthenticateAsync()
        {
            if(!Guid.TryParse(Request.Headers["X-CI-User"].ToString(),out var id)||!users.TryGetValue(id,out var role))
                return Task.FromResult(AuthenticateResult.NoResult());
            var identity=new ClaimsIdentity(new[]{new Claim(ClaimTypes.NameIdentifier,id.ToString()),new Claim(ClaimTypes.Role,role.ToString())},Scheme.Name);
            return Task.FromResult(AuthenticateResult.Success(new AuthenticationTicket(new ClaimsPrincipal(identity),Scheme.Name)));
        }
    }
    private sealed class SelectedControllers:IApplicationFeatureProvider<ControllerFeature>
    {
        public void PopulateFeature(IEnumerable<ApplicationPart> parts,ControllerFeature feature)
        {
            var allowed=new[]{typeof(WaterBenchBatchEdgeController),typeof(WaterBenchMediaController),
                typeof(WaterBenchNh3EdgeController),typeof(WaterBenchReceiptController),typeof(WaterBenchBatchController),typeof(WaterBenchNh3Controller),typeof(WaterBenchResultController),typeof(MediaController)};
            foreach(var c in feature.Controllers.Where(c=>!allowed.Contains(c.AsType())).ToArray())feature.Controllers.Remove(c);
        }
    }
    private sealed class PrivateStorage:IMediaStorageService
    {
        private readonly ConcurrentDictionary<string,byte[]> _files=new();
        public string ProviderName=>"GoogleDrive"; // only the interface is substituted; no Google credentials or network
        public int Uploads,Reads,PrivateChecks,Deletes;
        public bool CorruptNextRead,RejectNextPrivateCheck;
        public string? DeniedKey;
        public byte[] Copy(string key)=>_files[key].ToArray();
        public void Replace(string key,byte[] bytes)=>_files[key]=bytes.ToArray();
        public int Count=>_files.Count;
        public PrivateStorage IndependentCopy()
        {
            var copy=new PrivateStorage();
            foreach(var item in _files)Assert.True(copy._files.TryAdd(item.Key,item.Value.ToArray()));
            return copy;
        }
        public async Task<MediaUploadResult> UploadAsync(Stream data,string fileName,string contentType,string category,CancellationToken ct=default,bool publicRead=false)
        {
            Assert.False(publicRead);Assert.Equal("image/jpeg",contentType);Assert.Contains("04_PhanTichNuoc",category);
            using var ms=new MemoryStream();await data.CopyToAsync(ms,ct);var bytes=ms.ToArray();
            string key="ci-only-"+Guid.NewGuid().ToString("N");Assert.True(_files.TryAdd(key,bytes));Interlocked.Increment(ref Uploads);
            return new(key,null,null,null,bytes.LongLength);
        }
        public Task EnsurePrivateAccessAsync(string key,CancellationToken ct=default)
        {
            if(!_files.ContainsKey(key))throw AppException.NotFound("Synthetic private media");
            Interlocked.Increment(ref PrivateChecks);
            if(RejectNextPrivateCheck||DeniedKey==key)
            {RejectNextPrivateCheck=false;throw AppException.Conflict("Synthetic private ACL rejection.");}
            return Task.CompletedTask;
        }
        public Task<Stream> DownloadAsync(string key,CancellationToken ct=default)
        {
            Interlocked.Increment(ref Reads);var bytes=_files[key].ToArray();
            if(CorruptNextRead){CorruptNextRead=false;bytes[bytes.Length/2]^=1;}
            return Task.FromResult<Stream>(new MemoryStream(bytes,writable:false));
        }
        public Task DeleteAsync(string key,CancellationToken ct=default)
        {Assert.True(_files.TryRemove(key,out _));Interlocked.Increment(ref Deletes);return Task.CompletedTask;}
        public Task<string> EnsureShareLinkAsync(string key,CancellationToken ct=default)=>throw new InvalidOperationException("Private capture must not be shared.");
    }
    private sealed class AiTransport(bool unavailable):DelegatingHandler(new HttpClientHandler{AllowAutoRedirect=false})
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken ct)
        {
            if(unavailable)throw new HttpRequestException("Synthetic disconnected AI transport.");
            Assert.Equal(AiOrigin,new Uri(request.RequestUri!.GetLeftPart(UriPartial.Authority)).AbsoluteUri.TrimEnd('/'));
            return base.SendAsync(request,ct);
        }
    }
    private static TestServer Server(string cs,Fixture f,PrivateStorage storage,bool unavailable=false)=>new(new WebHostBuilder()
        .ConfigureServices(s=>{
            s.AddLogging();s.AddHttpContextAccessor();
            s.AddDbContext<AppDbContext>(o=>o.UseNpgsql(cs, npgsql => { npgsql.MigrationsAssembly(typeof(AppDbContext).Assembly.FullName); npgsql.MigrationsHistoryTable("__EFMigrationsHistory", "be"); npgsql.CommandTimeout(120); }));
            s.AddScoped<IUnitOfWork,UnitOfWork>();s.AddScoped<IKioskProvisioningService,KioskProvisioningService>();
            s.AddScoped<ICurrentUserService,CrabSenseBE.Api.Services.CurrentUserService>();
            s.AddSingleton<IMediaStorageService>(storage);
            s.AddScoped<IMediaService,MediaService>();
            s.AddHttpClient("water-ai-ci").ConfigurePrimaryHttpMessageHandler(()=>new AiTransport(unavailable));
            s.AddScoped<WaterAiClient>(sp=>new WaterAiClient(sp.GetRequiredService<IHttpClientFactory>().CreateClient("water-ai-ci"),AiConfig()));
            s.AddSingleton<IReadOnlyDictionary<Guid,UserRole>>(new Dictionary<Guid,UserRole>{
                [f.Admin]=UserRole.FarmAdministrator,[f.Outsider]=UserRole.FarmAdministrator,
                [f.Manager]=UserRole.FarmManager,[f.Staff]=UserRole.FarmStaff,[f.System]=UserRole.SystemAdministrator});
            s.AddAuthentication("ci").AddScheme<AuthenticationSchemeOptions,CiAuth>("ci",_=>{});s.AddAuthorization();
            s.AddControllers().AddApplicationPart(typeof(WaterBenchBatchEdgeController).Assembly)
                .ConfigureApplicationPartManager(m=>m.FeatureProviders.Add(new SelectedControllers()));
        })
        .Configure(a=>{a.UseMiddleware<ExceptionMiddleware>();a.UseRouting();a.UseAuthentication();a.UseAuthorization();
            a.UseEndpoints(e=>e.MapControllers());}));
    private static async Task<JsonElement> Data(HttpResponseMessage response)
    {
        var body=await response.Content.ReadAsStringAsync();
        Assert.True(response.StatusCode==HttpStatusCode.OK,$"Unexpected HTTP {(int)response.StatusCode}: {body}");
        using var doc=JsonDocument.Parse(body);Assert.True(doc.RootElement.GetProperty("success").GetBoolean());
        return doc.RootElement.GetProperty("data").Clone();
    }
    private static Task<HttpResponseMessage> Post(HttpClient client,Uri url,object value,string key=Secret)
    {
        // Request disposed after SendAsync completes.
        return Send();
        async Task<HttpResponseMessage> Send()
        {
            using var request=new HttpRequestMessage(HttpMethod.Post,url);
            request.Headers.Add("X-Kiosk-Key",key);request.Content=JsonContent.Create(value,value.GetType(),options:Json);
            return await client.SendAsync(request);
        }
    }
    private static async Task<HttpResponseMessage> FarmPost(HttpClient client,string path,object value,Guid user)
    {
        using var request=new HttpRequestMessage(HttpMethod.Post,new Uri(Origin,path));
        request.Headers.Add("X-CI-User",user.ToString());
        request.Content=JsonContent.Create(value,value.GetType(),options:Json);
        return await client.SendAsync(request);
    }
    private static Task<HttpResponseMessage> Get(HttpClient client,string path,Guid? user=null)
    {
        return Send();
        async Task<HttpResponseMessage> Send()
        {
            using var request=new HttpRequestMessage(HttpMethod.Get,new Uri(Origin,path));
            if(user.HasValue)request.Headers.Add("X-CI-User",user.Value.ToString());
            return await client.SendAsync(request);
        }
    }
    private sealed class DropMediaResponse(HttpMessageHandler inner):DelegatingHandler(inner)
    {
        internal bool DropNextSuccess;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken ct)
        {
            var response=await base.SendAsync(request,ct);
            if(DropNextSuccess&&request.RequestUri==MediaEndpoint&&response.StatusCode==HttpStatusCode.OK)
            {DropNextSuccess=false;response.Dispose();throw new HttpRequestException("Synthetic response loss after server commit.");}
            return response;
        }
    }
    private static byte[] Jpeg(SKColor color)
    {
        using var bitmap=new SKBitmap(32,32);bitmap.Erase(color);
        using var image=SKImage.FromBitmap(bitmap);using var data=image.Encode(SKEncodedImageFormat.Jpeg,90);return data.ToArray();
    }
    private static BenchBatchEvent SeedSpool(EvidenceSpool spool,Guid station,DateTimeOffset at)
    {
        var conn=Guid.NewGuid();var journal=new BatchObservationJournal(station,conn,Boot,spool);
        journal.Start($"BATCH START {Batch} mode=scheduled mask=7",null,at);
        var types=new[]{("NO2",Batch+"-1",1,300000,SKColors.Beige),("NO3",Batch+"-2",2,120000,SKColors.LightPink),
            ("NH3",Nh3Session,3,600000,SKColors.LightGreen)};
        foreach(var (analyte,sid,id,duration,color) in types)
        {
            journal.Session(JsonSerializer.SerializeToElement(new{batch_id=Batch,analyte,session_id=sid}),at.AddSeconds(1));
            if(analyte=="NH3")
                spool.Nh3Event(new(station,Guid.NewGuid(),conn,Boot,Batch,sid,"sample",at.AddSeconds(2),Master,Slave,
                    new Nh3SampleReading(500,550,7.5m,600,28.5m,3000),ClockEstimate:new(at.AddSeconds(2),at.AddMilliseconds(2050),at.AddMilliseconds(2100),100)));
            journal.Reaction($"BATCH REACTION {Batch} {id} start=1000 duration={duration}",at.AddSeconds(3));
        }
        foreach(var (analyte,sid,id,duration,color) in types.OrderBy(x=>x.Item4))
        {
            var imageAt=at.AddMilliseconds(3000+duration);
            journal.Image(JsonSerializer.SerializeToElement(new{batch_id=Batch,analyte,session_id=sid,capture_id=id}),imageAt);
            if(analyte=="NH3")spool.Nh3Event(new(station,Guid.NewGuid(),conn,Boot,Batch,sid,"image_link",imageAt.AddMilliseconds(100),Master,Slave,
                Image:new Nh3ImageObservation(id,601500,601000)));
            // Compatibility: NO3 outside calibrated color range.
            // Geometry-required: NO3 inside range but anchor shifted 2px; others aligned.
            var bytes=Optical(analyte=="NO3"&&!GeometryRequired?65:analyte=="NH3"?120:105,
                20+id,true,GeometryRequired&&analyte=="NO3"?2:0);
            spool.Frame(new ReceivedFrame((uint)id,(uint)id,100,100,WireProtocol.Crc32(bytes),bytes,imageAt.AddMilliseconds(500)),
                new{synthetic=true},new BenchMediaIdentity(station,conn,Boot,Batch,analyte,sid,imageAt,Master,Slave));
        }
        journal.Status(JsonSerializer.SerializeToElement(new{batch_id=Batch,state=2,mask=7,started=7,reacting=0,imaged=7,drained=7}),at.AddSeconds(605));
        var q=new BenchSyncQueue(spool,station);
        return Assert.IsType<BenchBatchEvent>(q.Prepare(Assert.Single(q.Scan().Ready)));
    }
    // REC05: source and target use only the explicitly guarded local CI service.
    // The same production DatabaseBackupService as REC01–04 restores be into a fresh target.
    private static async Task VerifyMediaRecovery(string cs,Fixture f,PrivateStorage storage,HttpClient source,
        string receiptPath,string resultsPath,WaterBenchResultController.AssessRequest freshRequest)
    {
        var sourceBuilder=new NpgsqlConnectionStringBuilder(cs){Pooling=false};
        Assert.Equal("127.0.0.1",sourceBuilder.Host);
        Assert.Equal(55439,sourceBuilder.Port);
        Assert.Equal("water_bench_ci",sourceBuilder.Database);
        Assert.Equal("water_bench_ci",sourceBuilder.Username);
        var pgBin=Environment.GetEnvironmentVariable("WATER_BENCH_REC05_PG_BIN")??throw new InvalidOperationException("Explicit PostgreSQL 16 client path required.");
        Assert.Equal("/usr/lib/postgresql/16/bin",pgBin);
        Assert.True(File.Exists(Path.Combine(pgBin,"pg_dump")));
        Assert.True(File.Exists(Path.Combine(pgBin,"pg_restore")));
        const string targetName="water_bench_recovery_ci";
        var targetBuilder=new NpgsqlConnectionStringBuilder(sourceBuilder.ConnectionString){Database=targetName};
        await using var sourceConnection=new NpgsqlConnection(sourceBuilder.ConnectionString);
        await sourceConnection.OpenAsync();
        await using(var identity=new NpgsqlCommand("SELECT current_database() || ':' || current_user",sourceConnection))
            Assert.Equal("water_bench_ci:water_bench_ci",(string)(await identity.ExecuteScalarAsync())!);
        await using(var version=new NpgsqlCommand("SHOW server_version_num",sourceConnection))
        {
            var number=int.Parse((string)(await version.ExecuteScalarAsync())!);
            Assert.InRange(number,160000,169999);
        }
        // CREATE DATABASE fails if the target already exists: never overwrite an existing DB.
        await using(var create=new NpgsqlCommand("CREATE DATABASE water_bench_recovery_ci",sourceConnection))
            await create.ExecuteNonQueryAsync();
        await using(var targetConnection=new NpgsqlConnection(targetBuilder.ConnectionString))
        {
            await targetConnection.OpenAsync();
            await using var identity=new NpgsqlCommand("SELECT current_database() || ':' || current_user",targetConnection);
            Assert.Equal("water_bench_recovery_ci:water_bench_ci",(string)(await identity.ExecuteScalarAsync())!);
        }
        AppDbContext Context(string connection)=>new(new DbContextOptionsBuilder<AppDbContext>().UseNpgsql(connection, npgsql => { npgsql.MigrationsAssembly(typeof(AppDbContext).Assembly.FullName); npgsql.MigrationsHistoryTable("__EFMigrationsHistory", "be"); npgsql.CommandTimeout(120); }).Options);
        await using var sourceDb=Context(sourceBuilder.ConnectionString);
        await using var targetDb=Context(targetBuilder.ConnectionString);
        await targetDb.Database.MigrateAsync();
        // Read full synthetic receipt inventory and persisted assessment from the source.
        async Task<JsonElement> Read(HttpClient client,string path,Guid user)
        {using var response=await Get(client,path,user);return await Data(response);}
        var inventory=await Read(source,receiptPath,f.Admin);
        var evidencePath=resultsPath+"/NO2/evidence";
        var proof=await Read(source,evidencePath,f.Admin);
        Assert.Equal("snapshot_verified",proof.GetProperty("provenanceStatus").GetString());
        Assert.False(proof.GetProperty("mediaContentRechecked").GetBoolean());
        Assert.False(proof.GetProperty("productionPublished").GetBoolean());
        var digest=proof.GetProperty("provenanceSha256").GetString();
        var imageId=proof.GetProperty("provenance").GetProperty("imageReceiptId").GetGuid();
        var estimateId=proof.GetProperty("assessmentId").GetGuid();
        var mediaRows=inventory.GetProperty("items").EnumerateArray().Where(x=>x.GetProperty("kind").GetString()=="media").ToArray();
        Assert.Equal(3,mediaRows.Length);
        var assets=await sourceDb.MediaAssets.AsNoTracking().Where(x=>x.DeviceId==f.Camera).ToListAsync();
        Assert.Equal(3,assets.Count);
        string Digest(byte[] data)=>Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant();
        foreach(var row in mediaRows)
        {
            var a=assets.Single(x=>x.Id==row.GetProperty("mediaId").GetGuid());
            Assert.False(a.IsShared);
            Assert.Equal(row.GetProperty("sha256").GetString(),Digest(storage.Copy(a.StorageKey)));
        }
        var sourceStorage=storage.IndependentCopy();
        var recoveredStorage=sourceStorage.IndependentCopy();
        var archiveDir=Path.Combine(Path.GetTempPath(),"water-bench-rec05-"+Guid.NewGuid().ToString("N"));
        DatabaseBackupService Service(string connection)=>new(new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string,string?>{
            ["ConnectionStrings:DefaultConnection"]=connection,["Backup:Directory"]=archiveDir,
            ["Backup:MinimumFreeBytes"]="16777216",["Backup:PgBin"]=pgBin
        }).Build(),NullLogger<DatabaseBackupService>.Instance);
        async Task<string[]> Ledger(AppDbContext db)
        {
            // IDs and payload digests, not a serialization of real business rows.
            var receipts=await db.WaterBenchEvidence.AsNoTracking().OrderBy(x=>x.Id).Select(x=>new{x.Id,x.PayloadSha256}).ToListAsync();
            var assessments=await db.WaterBenchResultAssessments.AsNoTracking().OrderBy(x=>x.Id).Select(x=>new{x.Id,x.RequestHash,x.EvidenceJson}).ToListAsync();
            var attempts=await db.WaterBenchAiAttempts.AsNoTracking().OrderBy(x=>x.Id).Select(x=>new{x.Id,x.State}).ToListAsync();
            var media=await db.MediaAssets.AsNoTracking().OrderBy(x=>x.Id).Select(x=>new{x.Id,x.StorageKey,x.SizeBytes,x.IsShared}).ToListAsync();
            return new[]{JsonSerializer.Serialize(receipts,Json),JsonSerializer.Serialize(assessments,Json),
                JsonSerializer.Serialize(attempts,Json),JsonSerializer.Serialize(media,Json),
                string.Join("|",await db.Database.GetAppliedMigrationsAsync())};
        }
        var originalLedger=await Ledger(sourceDb);
        try
        {
            var backup=Service(sourceBuilder.ConnectionString);
            var restore=Service(targetBuilder.ConnectionString);
            var archive=await backup.CreateAsync();
            Assert.NotNull(backup.ResolvePath(archive.Info.FileName));
            await restore.RestoreAsync(archive.Info.FileName);
            Assert.False(restore.IsMaintenanceMode);
            Assert.Equal(originalLedger,await Ledger(targetDb));
            Assert.Equal(originalLedger,await Ledger(sourceDb));
            // Fresh host and independent private-storage map: no old HTTP context or shared byte array.
            using var targetHost=Server(targetBuilder.ConnectionString,f,recoveredStorage,true);
            using var client=targetHost.CreateClient();
            Assert.Equal(inventory.GetRawText(),(await Read(client,receiptPath,f.Admin)).GetRawText());
            var restoredProof=await Read(client,evidencePath,f.Admin);
            Assert.Equal(proof.GetRawText(),restoredProof.GetRawText());
            Assert.Equal(estimateId,restoredProof.GetProperty("assessmentId").GetGuid());
            Assert.Equal(digest,restoredProof.GetProperty("provenanceSha256").GetString());
            var pending=mediaRows.Single(x=>x.GetProperty("analyte").GetString()=="NO3");
            var pendingAsset=assets.Single(x=>x.Id==pending.GetProperty("mediaId").GetGuid());
            var pendingPath=$"/api/media/{pendingAsset.Id}/content";
            var no2=mediaRows.Single(x=>x.GetProperty("analyte").GetString()=="NO2");
            var no2Asset=assets.Single(x=>x.Id==no2.GetProperty("mediaId").GetGuid());
            var no2Path=$"/api/media/{no2Asset.Id}/content";
            async Task CheckProofFlags()
            {
                var persisted=await Read(client,evidencePath,f.Admin);
                Assert.Equal(digest,persisted.GetProperty("provenanceSha256").GetString());
                Assert.Equal("snapshot_verified",persisted.GetProperty("provenanceStatus").GetString());
                Assert.False(persisted.GetProperty("mediaContentRechecked").GetBoolean());
                Assert.False(persisted.GetProperty("chemicalResultValidated").GetBoolean());
                Assert.False(persisted.GetProperty("productionPublished").GetBoolean());
            }
            // Missing external media despite a successful DB restore. The pending NO3 channel
            // has no assessment; never use an idempotent replay as a new inference check.
            await recoveredStorage.DeleteAsync(no2Asset.StorageKey);
            using(var missing=await Get(client,no2Path,f.Admin))Assert.Equal(HttpStatusCode.NotFound,missing.StatusCode);
            await CheckProofFlags();
            recoveredStorage.Replace(no2Asset.StorageKey,sourceStorage.Copy(no2Asset.StorageKey));
            var pendingBytes=sourceStorage.Copy(pendingAsset.StorageKey);
            await recoveredStorage.DeleteAsync(pendingAsset.StorageKey);
            using(var missing=await Get(client,pendingPath,f.Admin))Assert.Equal(HttpStatusCode.NotFound,missing.StatusCode);
            using(var denied=await FarmPost(client,resultsPath+"/NO3/assessment",freshRequest,f.Admin))
                Assert.Equal(HttpStatusCode.NotFound,denied.StatusCode);
            Assert.Equal(originalLedger,await Ledger(targetDb));
            recoveredStorage.Replace(pendingAsset.StorageKey,pendingBytes);
            recoveredStorage.DeniedKey=pendingAsset.StorageKey;
            using(var denied=await Get(client,pendingPath,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            using(var denied=await FarmPost(client,resultsPath+"/NO3/assessment",freshRequest,f.Admin))
                Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            recoveredStorage.DeniedKey=null;
            var corrupt=pendingBytes.ToArray();corrupt[corrupt.Length/2]^=1;
            recoveredStorage.Replace(pendingAsset.StorageKey,corrupt);
            using(var denied=await FarmPost(client,resultsPath+"/NO3/assessment",freshRequest,f.Admin))
                Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            // M05: restored media must fail closed before any unverified bytes are returned.
            try
            {
                foreach(var invalid in new[]{corrupt,pendingBytes[..^1],pendingBytes.Concat(new byte[]{0}).ToArray()})
                {
                    recoveredStorage.Replace(pendingAsset.StorageKey,invalid);
                    using var raw=await Get(client,pendingPath,f.Admin);
                    Assert.Equal(HttpStatusCode.Conflict,raw.StatusCode);
                }
            }
            finally{recoveredStorage.Replace(pendingAsset.StorageKey,pendingBytes);}
            Assert.Equal(originalLedger,await Ledger(targetDb));
            recoveredStorage.Replace(pendingAsset.StorageKey,pendingBytes);
            foreach(var item in mediaRows)
            {
                var a=assets.Single(x=>x.Id==item.GetProperty("mediaId").GetGuid());
                var mediaPath=$"/api/media/{a.Id}/content";
                int reads=recoveredStorage.Reads;
                using(var denied=await Get(client,mediaPath))Assert.Equal(HttpStatusCode.Unauthorized,denied.StatusCode);
                using(var denied=await Get(client,mediaPath,f.Outsider))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
                using(var denied=await Get(client,mediaPath,f.System))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
                Assert.Equal(reads,recoveredStorage.Reads);
                foreach(var reader in new[]{f.Admin,f.Manager,f.Staff})
                {
                    using var ok=await Get(client,mediaPath,reader);
                    Assert.Equal(HttpStatusCode.OK,ok.StatusCode);
                    Assert.Equal("image/jpeg",ok.Content.Headers.ContentType?.MediaType);
                    var bytes=await ok.Content.ReadAsByteArrayAsync();
                    Assert.Equal(a.SizeBytes,bytes.LongLength);
                    Assert.Equal(item.GetProperty("sha256").GetString(),Digest(bytes));
                }
            }
            using(var denied=await Get(client,evidencePath,f.Outsider))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            await CheckProofFlags();
            // Invalid receipt digest and altered assessment evidence must fail closed on target only.
            var image=await targetDb.WaterBenchEvidence.AsNoTracking().SingleAsync(x=>x.Id==imageId);
            var damagedDigest=image.PayloadSha256[0]=='0'?"1"+image.PayloadSha256[1..]:"0"+image.PayloadSha256[1..];
            try
            {
                Assert.Equal(1,await targetDb.WaterBenchEvidence.Where(x=>x.Id==imageId).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.PayloadSha256,damagedDigest)));
                int reads=recoveredStorage.Reads;
                using(var denied=await Get(client,no2Path,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
                Assert.Equal(reads,recoveredStorage.Reads);
                using(var denied=await Get(client,receiptPath,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
                using(var denied=await Get(client,evidencePath,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            }
            finally
            {await targetDb.WaterBenchEvidence.Where(x=>x.Id==imageId).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.PayloadSha256,image.PayloadSha256));}
            var originalCapture=image.CaptureId;
            try
            {
                Assert.Equal(1,await targetDb.WaterBenchEvidence.Where(x=>x.Id==imageId).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.CaptureId,(int?)65536)));
                int reads=recoveredStorage.Reads;
                using(var denied=await Get(client,no2Path,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
                Assert.Equal(reads,recoveredStorage.Reads);
            }
            finally
            {await targetDb.WaterBenchEvidence.Where(x=>x.Id==imageId).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.CaptureId,originalCapture));}
            try
            {
                Assert.Equal(1,await targetDb.MediaAssets.Where(x=>x.Id==no2Asset.Id).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.IsShared,true)));
                int reads=recoveredStorage.Reads;
                using(var denied=await Get(client,no2Path,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
                Assert.Equal(reads,recoveredStorage.Reads);
            }
            finally
            {await targetDb.MediaAssets.Where(x=>x.Id==no2Asset.Id).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.IsShared,false));}
            using(var restored=await Get(client,no2Path,f.Admin))
            {
                Assert.Equal(HttpStatusCode.OK,restored.StatusCode);
                Assert.Equal(sourceStorage.Copy(no2Asset.StorageKey),await restored.Content.ReadAsByteArrayAsync());
            }
            var assessment=await targetDb.WaterBenchResultAssessments.AsNoTracking().SingleAsync(x=>x.Id==estimateId);
            var altered=assessment.EvidenceJson.Replace(digest!,new string('0',64),StringComparison.Ordinal);
            Assert.NotEqual(assessment.EvidenceJson,altered);
            try
            {
                Assert.Equal(1,await targetDb.WaterBenchResultAssessments.Where(x=>x.Id==estimateId).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.EvidenceJson,altered)));
                using(var denied=await Get(client,evidencePath,f.Admin))Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            }
            finally
            {await targetDb.WaterBenchResultAssessments.Where(x=>x.Id==estimateId).ExecuteUpdateAsync(u=>u.SetProperty(x=>x.EvidenceJson,assessment.EvidenceJson));}
            await CheckProofFlags();
            Assert.Equal(inventory.GetRawText(),(await Read(client,receiptPath,f.Admin)).GetRawText());
            Assert.Equal(originalLedger,await Ledger(targetDb));
            Assert.Equal(originalLedger,await Ledger(sourceDb));
            Assert.Equal(0,recoveredStorage.Uploads);
            Assert.Equal(3,recoveredStorage.Count);
            foreach(var a in assets)Assert.Equal(sourceStorage.Copy(a.StorageKey),storage.Copy(a.StorageKey));
            Assert.Empty(await targetDb.WaterAnalysisRuns.Where(x=>x.FarmingAreaId==f.Area).ToListAsync());
            // Only a redacted result file; no archive, images, IDs or credentials retained.
            var evidence=Environment.GetEnvironmentVariable("WATER_BENCH_REC05_EVIDENCE")??throw new InvalidOperationException("REC05 evidence path required.");
            await using var output=new FileStream(evidence,FileMode.CreateNew,FileAccess.Write,FileShare.None);
            await JsonSerializer.SerializeAsync(output,new{schema_version=1,scope="isolated_synthetic_postgresql_private_storage_double",
                geometry_required=GeometryRequired,media_count=mediaRows.Length,receipt_count=inventory.GetProperty("total").GetInt32(),
                restored=true,source_unchanged=true,missing_rejected=true,acl_rejected=true,inference_hash_rejected=true,
                receipt_digest_rejected=true,provenance_digest_rejected=true,correct_bytes_verified=true,raw_content_hash_guard=true,
                production_published=false,real_drive_verified=false});
        }
        finally
        {if(Directory.Exists(archiveDir))Directory.Delete(archiveDir,true);}
        // Both isolated databases are discarded with the CI service container.
    }
    [Fact]
    public async Task ScheduledThreeAnalytes_RealBackendAndPostgres_DuplicateLossRecoveryAndScope()
    {
        var cs=Connection();var at=DateTimeOffset.UtcNow.AddMinutes(-30);
        // Deterministic .NET submicrosecond clock evidence; Python datetime must round-trip the wire time.
        at=at.AddTicks(7-at.Ticks%10);
        Assert.Equal(7L,at.Ticks%10);
        var f=await Seed(cs,at);
        var root=Path.Combine(Path.GetTempPath(),"water-bench-ci-"+Guid.NewGuid().ToString("N"));
        var storage=new PrivateStorage();using var server=Server(cs,f,storage);
        using var direct=server.CreateClient();direct.BaseAddress=Origin;
        using var drop=new DropMediaResponse(server.CreateHandler());using var client=new HttpClient(drop){BaseAddress=Origin};
        try
        {
            var spool=new EvidenceSpool(root,4*1024*1024,200);var start=SeedSpool(spool,f.Station,at);
            var q=new BenchSyncQueue(spool,f.Station);
            using(var rejected=await Post(direct,BatchEndpoint,start,"invalid-ci-key"))Assert.Equal(HttpStatusCode.Unauthorized,rejected.StatusCode);
            using(var rejected=await Post(direct,BatchEndpoint,start,OtherSecret))Assert.Equal(HttpStatusCode.NotFound,rejected.StatusCode);
            using(var rejected=await Post(direct,BatchEndpoint,start with{EventId=Guid.NewGuid(),Sequence=2,Type="session",Analyte="NO2",SessionId=Batch+"-1"}))
                Assert.Equal(HttpStatusCode.Conflict,rejected.StatusCode);
            // Two independent HTTP scopes and DB transactions race the same event.
            var results=await Task.WhenAll(Post(direct,BatchEndpoint,start),Post(direct,BatchEndpoint,start));
            Guid firstReceipt;
            using(results[0])using(results[1])
            {
                var a=await Data(results[0]);var b=await Data(results[1]);
                firstReceipt=a.GetProperty("receiptId").GetGuid();Assert.Equal(firstReceipt,b.GetProperty("receiptId").GetGuid());
                Assert.NotEqual(a.GetProperty("duplicate").GetBoolean(),b.GetProperty("duplicate").GetBoolean());
            }
            using(var changed=await Post(direct,BatchEndpoint,start with{Mode="manual"}))Assert.Equal(HttpStatusCode.Conflict,changed.StatusCode);
            // Normal sender receives the same receipt and syncs all timeline and NH3 prerequisites.
            for(int n=0;n<13;n++)
            {
                var next=q.Scan().Ready.FirstOrDefault(x=>x.Kind=="batch")??q.Scan().Ready.FirstOrDefault(x=>x.Kind=="nh3");
                if(next is null)break;
                var result=await BackendBenchBatchSync.SendNext(client,BatchEndpoint,Secret,q,default,true,true);
                Assert.True(result.Acknowledged,result.State+" HTTP "+result.HttpStatus);
            }
            Assert.Equal(13,q.Scan().Acknowledged);Assert.Equal(3,q.Scan().Pending);
            var media=Assert.Single(q.Scan().Ready);Assert.Equal("media",media.Kind);
            // Simulated Drive ACL rejection after upload must roll back and clean up before ACK.
            storage.RejectNextPrivateCheck=true;
            var aclFailure=await BackendBenchBatchSync.SendNext(client,BatchEndpoint,Secret,q,default,true,true);
            Assert.Equal("backend_conflict",aclFailure.State);Assert.Equal(1,storage.Deletes);
            Assert.Equal(0,storage.Count);Assert.Equal(0,storage.Reads);Assert.Equal(3,q.Scan().Pending);
            // Storage corrupt readback must roll back and clean up, without ACK.
            storage.CorruptNextRead=true;
            var failure=await BackendBenchBatchSync.SendNext(client,BatchEndpoint,Secret,q,default,true,true);
            Assert.Equal("backend_conflict",failure.State);Assert.Equal(2,storage.Deletes);Assert.Equal(0,storage.Count);
            Assert.Equal(3,q.Scan().Pending);
            // Server commits the valid capture, but the kiosk loses the response.
            drop.DropNextSuccess=true;
            var lost=await BackendBenchBatchSync.SendNext(client,BatchEndpoint,Secret,q,default,true,true);
            Assert.Equal("transport_unavailable",lost.State);Assert.Equal(1,storage.Count);Assert.Equal(3,q.Scan().Pending);
            spool=new EvidenceSpool(root,4*1024*1024,200);
            q=new BenchSyncQueue(spool,f.Station);
            Assert.Equal(media.EventId,Assert.Single(q.Scan().Ready).EventId);
            Assert.True((await BackendBenchBatchSync.SendNext(client,BatchEndpoint,Secret,q,default,true,true)).Acknowledged);
            Assert.Equal(3,storage.Uploads); // ACL rejection + corrupt attempt + committed image; no duplicate upload
            for(int n=0;n<2;n++)Assert.True((await BackendBenchBatchSync.SendNext(client,BatchEndpoint,Secret,q,default,true,true)).Acknowledged);
            Assert.Equal(0,q.Scan().Pending);Assert.Equal(16,q.Scan().Acknowledged);
            Assert.Equal(5,storage.Uploads);Assert.Equal(4,storage.Reads);Assert.Equal(5,storage.PrivateChecks);Assert.Equal(3,storage.Count);
            string path=$"/api/areas/{f.Area}/water-bench/batches/{f.Station}/{Boot}/{Batch}/receipts";
            using(var unauth=await Get(direct,path))Assert.Equal(HttpStatusCode.Unauthorized,unauth.StatusCode);
            using(var denied=await Get(direct,path,f.System))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            using(var denied=await Get(direct,path,f.Outsider))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            using(var denied=await Get(direct,path.Replace(f.Area.ToString(),f.OtherArea.ToString()),f.Admin))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            using(var wrongStation=await Get(direct,path.Replace(f.Station.ToString(),f.OtherStation.ToString()),f.Admin))
                Assert.Equal(HttpStatusCode.NotFound,wrongStation.StatusCode);
            foreach(var user in new[]{f.Manager,f.Staff})
            {using var response=await Get(direct,path,user);Assert.Equal(16,(await Data(response)).GetProperty("total").GetInt32());}
            using var remoteResponse=await Get(direct,path,f.Admin);var remote=await Data(remoteResponse);
            Assert.Equal(16,remote.GetProperty("total").GetInt32());Assert.Equal(11,remote.GetProperty("timelineCount").GetInt32());
            Assert.Equal(3,remote.GetProperty("mediaCount").GetInt32());Assert.Equal(2,remote.GetProperty("nh3Count").GetInt32());
            Assert.False(remote.GetProperty("chemicalResultValidated").GetBoolean());Assert.False(remote.GetProperty("driveContentRechecked").GetBoolean());
            var local=JsonSerializer.SerializeToElement(q.BatchReceipts(Boot,Batch),Json);
            Assert.True(local.GetProperty("inventoryComplete").GetBoolean());
            var localItems=local.GetProperty("items").EnumerateArray().ToDictionary(x=>x.GetProperty("eventId").GetGuid());
            foreach(var item in remote.GetProperty("items").EnumerateArray())
            {
                var id=item.GetProperty("eventId").GetGuid();var localItem=localItems[id];
                Assert.Equal(item.GetProperty("receiptId").GetGuid(),localItem.GetProperty("receiptId").GetGuid());
                Assert.Equal(item.GetProperty("kind").GetString(),localItem.GetProperty("kind").GetString());
                if(item.GetProperty("kind").GetString()=="media")
                {
                    Assert.Equal(item.GetProperty("mediaId").GetGuid(),localItem.GetProperty("mediaId").GetGuid());
                    Assert.Equal(item.GetProperty("sha256").GetString(),localItem.GetProperty("sha256").GetString());
                    Assert.True(item.GetProperty("privateMediaMetadataPresent").GetBoolean());
                }
            }
            Assert.Equal(firstReceipt,localItems[start.EventId].GetProperty("receiptId").GetGuid());
            await using var db=new AppDbContext(new DbContextOptionsBuilder<AppDbContext>().UseNpgsql(cs, npgsql => { npgsql.MigrationsAssembly(typeof(AppDbContext).Assembly.FullName); npgsql.MigrationsHistoryTable("__EFMigrationsHistory", "be"); npgsql.CommandTimeout(120); }).Options);
            Assert.Equal(16,await db.WaterBenchEvidence.CountAsync(x=>x.StationId==f.Station));
            Assert.Equal(3,await db.MediaAssets.CountAsync(x=>x.DeviceId==f.Camera&&!x.IsShared));
            Assert.Empty(await db.WaterBenchResultAssessments.ToListAsync());Assert.Empty(await db.WaterAnalysisRuns.Where(x=>x.FarmingAreaId==f.Area).ToListAsync());
            Assert.Equal(3,Directory.GetFiles(root,"*.jpg").Length);
            // P2.3.6: actual Python, persisted receipts and actual PostgreSQL attempt ledger.
            string resultsPath=path[..^"/receipts".Length]+"/results";
            var profiles=await db.WaterColorCalibrations.AsNoTracking().Where(p=>p.FarmingAreaId==f.Area).ToListAsync();
            var samples=profiles.OrderBy(p=>p.Analyte).Select(p=>new WaterBenchResultController.BatchAssessItem(p.Analyte,
                new WaterBenchResultController.AssessRequest(Guid.NewGuid(),"estimate","synthetic-ci-only",p.Id,p.ReagentLot,
                    Protocol(p.Analyte).ReactionSeconds,15,"RAS_RETURN",true))).ToArray();
            var batchRequest=new WaterBenchResultController.BatchAssessRequest(samples);
            // Verify authenticated media reads against the committed Kiosk receipt.
            var no2Receipt=remote.GetProperty("items").EnumerateArray().Single(x=>
                x.GetProperty("kind").GetString()=="media"&&x.GetProperty("analyte").GetString()=="NO2");
            var mediaId=no2Receipt.GetProperty("mediaId").GetGuid();
            var expectedHash=no2Receipt.GetProperty("sha256").GetString();
            var asset=await db.MediaAssets.AsNoTracking().SingleAsync(x=>x.Id==mediaId);
            Assert.False(asset.IsShared);
            var mediaPath=$"/api/media/{mediaId}/content";
            var beforeDenied=storage.Reads;
            using(var denied=await Get(direct,mediaPath))Assert.Equal(HttpStatusCode.Unauthorized,denied.StatusCode);
            using(var denied=await Get(direct,mediaPath,f.Outsider))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            Assert.Equal(beforeDenied,storage.Reads);
            foreach(var reader in new[]{f.Admin,f.Manager,f.Staff})
            {
                using var response=await Get(direct,mediaPath,reader);
                Assert.Equal(HttpStatusCode.OK,response.StatusCode);
                Assert.Equal("image/jpeg",response.Content.Headers.ContentType?.MediaType);
                var downloaded=await response.Content.ReadAsByteArrayAsync();
                Assert.Equal(asset.SizeBytes,downloaded.LongLength);
                Assert.Equal(expectedHash,Convert.ToHexString(SHA256.HashData(downloaded)).ToLowerInvariant());
            }
            var no2Request=samples.Single(x=>x.Analyte=="NO2").Assessment;
            // Post-receipt ACL change: no download, inference reservation or assessment.
            storage.DeniedKey=asset.StorageKey;
            var beforeAcl=storage.Reads;
            using(var denied=await Get(direct,mediaPath,f.Admin))
                Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            using(var denied=await FarmPost(direct,resultsPath+"/NO2/assessment",no2Request,f.Admin))
                Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
            Assert.Equal(beforeAcl,storage.Reads);
            storage.DeniedKey=null;
            // Same-length byte tampering after receipt must fail before reserving an AI attempt.
            var original=storage.Copy(asset.StorageKey);
            var tampered=original.ToArray();tampered[tampered.Length/2]^=1;
            try
            {
                storage.Replace(asset.StorageKey,tampered);
                using(var raw=await Get(direct,mediaPath,f.Admin))Assert.Equal(HttpStatusCode.Conflict,raw.StatusCode);
                using var denied=await FarmPost(direct,resultsPath+"/NO2/assessment",no2Request,f.Admin);
                Assert.Equal(HttpStatusCode.Conflict,denied.StatusCode);
                Assert.Empty(await db.WaterBenchAiAttempts.AsNoTracking().ToListAsync());
                Assert.Empty(await db.WaterBenchResultAssessments.AsNoTracking().ToListAsync());
                Assert.Equal(16,await db.WaterBenchEvidence.CountAsync(x=>x.StationId==f.Station));
            }
            finally{storage.Replace(asset.StorageKey,original);}
            Assert.Equal(3,storage.Count);
            Assert.Empty(await db.WaterBenchAiAttempts.AsNoTracking().ToListAsync());
            using(var ready=await Get(direct,resultsPath+"/ai-readiness",f.Admin))
                Assert.All((await Data(ready)).GetProperty("channels").EnumerateArray(),x=>
                    Assert.Equal("operator_confirmation_required",x.GetProperty("status").GetString()));
            foreach(var user in new[]{f.Manager,f.Staff,f.System,f.Outsider})
            {
                using var denied=await FarmPost(direct,resultsPath+"/batch-assessment",batchRequest,user);
                Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            }
            foreach(var user in new[]{f.Manager,f.Staff})
            {
                using var status=await Get(direct,resultsPath+"/retry-status",user);
                Assert.All((await Data(status)).GetProperty("channels").EnumerateArray(),x=>Assert.Equal("not_attempted",x.GetProperty("status").GetString()));
            }
            using(var denied=await Get(direct,resultsPath+"/retry-status",f.System))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            using(var denied=await Get(direct,resultsPath+"/retry-status",f.Outsider))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            // Dispose the faulted host, not its database. No secret or image is modified on retry.
            using(var unavailable=Server(cs,f,storage,true))
            using(var failedClient=unavailable.CreateClient())
            using(var failed=await FarmPost(failedClient,resultsPath+"/batch-assessment",batchRequest,f.Admin))
            {
                var body=await Data(failed);Assert.Equal("failed",body.GetProperty("status").GetString());
                Assert.All(body.GetProperty("results").EnumerateArray(),x=>Assert.Equal(503,x.GetProperty("httpStatus").GetInt32()));
            }
            Assert.Empty(await db.WaterBenchResultAssessments.AsNoTracking().ToListAsync());
            var attempts=await db.WaterBenchAiAttempts.AsNoTracking().ToListAsync();
            Assert.Equal(3,attempts.Count);Assert.All(attempts,x=>Assert.Equal("retryable",x.State));
            // Deterministic time advance in isolated CI DB; one crash-left running lease and two elapsed backoffs.
            await db.WaterBenchAiAttempts.ExecuteUpdateAsync(u=>u.SetProperty(x=>x.RetryAfter,DateTime.UtcNow.AddSeconds(-1)));
            await db.WaterBenchAiAttempts.Where(x=>x.Id==attempts[0].Id).ExecuteUpdateAsync(u=>
                u.SetProperty(x=>x.State,"running").SetProperty(x=>x.LeaseUntil,DateTime.UtcNow.AddSeconds(-1)));
            using(var recoveredHost=Server(cs,f,storage))
            using(var recoveredClient=recoveredHost.CreateClient())
            {
                using var response=await FarmPost(recoveredClient,resultsPath+"/batch-assessment",batchRequest,f.Admin);
                var result=await Data(response);Assert.Equal("partial",result.GetProperty("status").GetString());
                var channels=result.GetProperty("results").EnumerateArray().ToDictionary(x=>x.GetProperty("analyte").GetString()!);
                Assert.Equal("estimate_review_required",channels["NO2"].GetProperty("status").GetString());
                Assert.Equal("estimate_review_required",channels["NH3"].GetProperty("status").GetString());
                Assert.Equal(400,channels["NO3"].GetProperty("httpStatus").GetInt32());
                Assert.False(result.GetProperty("productionPublished").GetBoolean());
                // Exact retry returns prior successful results, rejected sample does not infer again.
                using var replay=await FarmPost(recoveredClient,resultsPath+"/batch-assessment",batchRequest,f.Admin);
                Assert.Equal("partial",(await Data(replay)).GetProperty("status").GetString());
                Assert.Equal(6,await db.WaterBenchAiAttempts.CountAsync());
                Assert.Equal(2,await db.WaterBenchResultAssessments.CountAsync());
                if(GeometryRequired)
                {
                    var accepted=await db.WaterBenchResultAssessments.AsNoTracking().ToListAsync();
                    Assert.All(accepted,row=>{
                        using var evidence=JsonDocument.Parse(row.EvidenceJson);
                        Assert.Equal(WaterAiClient.GeometryAlgorithm,evidence.RootElement.GetProperty("algorithm").GetString());
                        var geometry=evidence.RootElement.GetProperty("reading").GetProperty("geometry");
                        Assert.Equal("aligned",geometry.GetProperty("status").GetString());
                        Assert.Equal(0,geometry.GetProperty("shift_px")[0].GetInt32());
                        Assert.Equal(0,geometry.GetProperty("shift_px")[1].GetInt32());
                        Assert.False(geometry.GetProperty("vial_identity_verified").GetBoolean());
                        Assert.False(geometry.GetProperty("liquid_level_verified").GetBoolean());
                    });
                    Console.WriteLine("T08_GEOMETRY_PERSISTED_ALIGNED_ONLY=1");
                }
                using var proof=await Get(recoveredClient,resultsPath+"/NH3/evidence",f.Admin);
                Assert.Equal("snapshot_verified",(await Data(proof)).GetProperty("provenanceStatus").GetString());
                using var statuses=await Get(recoveredClient,resultsPath+"/retry-status",f.Admin);
                Assert.Contains((await Data(statuses)).GetProperty("channels").EnumerateArray(),x=>
                    x.GetProperty("analyte").GetString()=="NO3"&&x.GetProperty("status").GetString()=="retest_recommended");
                // NO3 failed optical QC and has no assessment yet. Use a new request ID.
                var freshNo3=samples.Single(x=>x.Analyte=="NO3").Assessment with { RequestId=Guid.NewGuid() };
                await VerifyMediaRecovery(cs,f,storage,recoveredClient,path,resultsPath,freshNo3);
                var ammonia=new WaterBenchResultController.AmmoniaRequest(Guid.NewGuid(),"equilibrium",f.SalinityMeasurement,true,true,"synthetic-ci-only");
                using var converted=await FarmPost(recoveredClient,resultsPath+"/NH3/ammonia-reference",ammonia,f.Admin);
                var reference=await Data(converted);
                Assert.Equal("estimated",reference.GetProperty("result").GetProperty("status").GetString());
                Assert.Equal(at.AddSeconds(2),reference.GetProperty("environment").GetProperty("sampleAt").GetDateTimeOffset());
                Assert.False(reference.GetProperty("chemicalResultValidated").GetBoolean());
                using var referenceReplay=await FarmPost(recoveredClient,resultsPath+"/NH3/ammonia-reference",ammonia,f.Admin);
                Assert.Equal(reference.GetProperty("requestId").GetGuid(),(await Data(referenceReplay)).GetProperty("requestId").GetGuid());
                using var retest=await FarmPost(recoveredClient,resultsPath+"/NO3/assessment",
                    new WaterBenchResultController.AssessRequest(Guid.NewGuid(),"needs_retest","synthetic rejected image"),f.Admin);
                Assert.Equal("needs_retest",(await Data(retest)).GetProperty("status").GetString());
            }
            Assert.Equal(3,await db.WaterBenchResultAssessments.CountAsync());
            Assert.Equal(6,await db.WaterBenchAiAttempts.CountAsync());
            Assert.Empty(await db.WaterAnalysisRuns.Where(x=>x.FarmingAreaId==f.Area).ToListAsync());
            Assert.Equal(16,await db.WaterBenchEvidence.CountAsync(x=>x.StationId==f.Station));
            Assert.Equal(3,storage.Count);
            // Command and cleaning may share the same request/run GUID, but not their stream identity.
            var auditId=Guid.NewGuid();var auditConnection=Guid.NewGuid();var auditAt=DateTimeOffset.UtcNow;
            var command=new BenchCommand(auditId,"cleanStart",Mask:1);
            var attempt=new BenchCommandAttempt(1,auditId,f.Station,auditConnection,Boot,1,command,
                WaterBenchSession.BuildCommand(command)!,auditAt);
            var attemptHash=spool.BeginCommand(attempt);
            spool.FinishCommand(new(1,auditId,auditConnection,Boot,1,attemptHash,"unknown","ack_timeout_no_replay",auditAt));
            var cleaning=new BenchCleaningJournal(f.Station,auditConnection,Boot,auditId,1,spool);
            cleaning.Begin(auditAt);cleaning.Interrupt("ack_timeout_no_replay",auditAt);
            spool.StageAudits(f.Station);spool.StageAudits(f.Station);
            Assert.Equal(4,q.Scan().Pending);
            var auditEndpoint=new Uri(Origin,"/api/edge/water-bench/audit-events");
            var firstAudit=q.Scan().Ready.First(x=>x.Kind=="audit");
            var auditBody=q.Prepare(firstAudit);
            using(var denied=await Post(direct,auditEndpoint,auditBody,OtherSecret))
                Assert.Equal(HttpStatusCode.NotFound,denied.StatusCode);
            using(var accepted=await Post(direct,auditEndpoint,auditBody))
                Assert.False((await Data(accepted)).GetProperty("duplicate").GetBoolean());
            using(var duplicate=await Post(direct,auditEndpoint,auditBody))
                Assert.True((await Data(duplicate)).GetProperty("duplicate").GetBoolean());
            // Reopen the shared spool and queue together, preserving all outstanding receipt reservations.
            spool=new EvidenceSpool(root,4*1024*1024,200);q=new BenchSyncQueue(spool,f.Station);
            for(int i=0;i<4;i++)
            {
                var result=await BackendBenchBatchSync.SendNext(direct,BatchEndpoint,Secret,q,CancellationToken.None);
                Assert.True(result.Acknowledged,$"Audit sync {i}: {result.State} HTTP {result.HttpStatus}");
            }
            Assert.Equal(0,q.Scan().Pending);
            var auditPath=$"/api/areas/{f.Area}/water-bench/batches/audit/{f.Station}";
            using(var denied=await Get(direct,auditPath,f.Outsider))Assert.Equal(HttpStatusCode.Forbidden,denied.StatusCode);
            using(var accepted=await Get(direct,auditPath,f.Admin))
                Assert.Equal(4,(await Data(accepted)).GetProperty("total").GetInt32());
            Assert.Equal(4,await db.WaterBenchEvidence.CountAsync(e=>e.StationId==f.Station&&
                (e.Kind=="command"||e.Kind=="command_outcome"||e.Kind=="clean_status")));
            // Abrupt process exit with an unfinished batch: close only the historical observation,
            // retaining its original boot and connection. No device dispatch is involved.
            const string interruptedBatch="abcdef0123456790";
            var interruptedConnection=Guid.NewGuid();
            var interruptedJournal=new BatchObservationJournal(f.Station,interruptedConnection,Boot,spool);
            interruptedJournal.Start("BATCH START "+interruptedBatch+" mode=manual mask=1",Guid.NewGuid(),auditAt);
            spool=new EvidenceSpool(root,4*1024*1024,200);
            Assert.Equal(1,spool.RecoverInterruptedBatches(f.Station,DateTimeOffset.UtcNow));
            Assert.Equal(0,spool.RecoverInterruptedBatches(f.Station,DateTimeOffset.UtcNow));
            q=new BenchSyncQueue(spool,f.Station);
            Assert.Equal(2,q.Scan().Pending);
            for(int i=0;i<2;i++)
            {
                var result=await BackendBenchBatchSync.SendNext(direct,BatchEndpoint,Secret,q,CancellationToken.None);
                Assert.True(result.Acknowledged,$"Restart sync {i}: {result.State} HTTP {result.HttpStatus}");
            }
            Assert.Equal(0,q.Scan().Pending);
            var interruptedPath=$"/api/areas/{f.Area}/water-bench/batches/{f.Station}/{Boot}/{interruptedBatch}";
            using(var recovered=await Get(direct,interruptedPath,f.Admin))
            {
                var timeline=(await Data(recovered)).GetProperty("timeline");
                Assert.Equal("interrupted_observed",timeline.GetProperty("status").GetString());
                Assert.Equal(interruptedConnection,timeline.GetProperty("connectionId").GetGuid());
                Assert.False(timeline.GetProperty("physicalCompletionVerified").GetBoolean());
            }
            // Revoked kiosk cannot obtain even an existing receipt.
            var kiosk=await db.FarmKiosks.SingleAsync(x=>x.Id==f.Kiosk);kiosk.Status="Revoked";await db.SaveChangesAsync();
            using var revoked=await Post(direct,BatchEndpoint,start);Assert.Equal(HttpStatusCode.Forbidden,revoked.StatusCode);
        }
        finally{if(Directory.Exists(root))Directory.Delete(root,true);}
    }
}
