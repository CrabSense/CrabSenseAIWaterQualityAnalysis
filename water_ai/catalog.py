from .thuy_phuoc import reference
"""Reference metadata only, never a calibrated model."""
def catalog():
    return [
      {"analyte":"NO2","kit":"Sera","revision":"04410-2015-06","sample_ml":5,"reaction_seconds":300,
       "chart_levels":[0,.5,1,2,5],"unit":"mg/L NO2",
       "source":"https://www.sera.de/fileadmin/user_upload/manuals/sourcefiles/04410_sera_Nitrit-Test_2015-06_INT.pdf",
       "other_chart":{"revision":"new-comparator","levels":["≤0.01","0.2","0.5","0.8","1","1.5","2","5"],
         "source":"https://www.sera.de/fileadmin/user_upload/manuals/sourcefiles/4001942044103-4001942560412-4001942560719-04410-GBI_Nitrite_Test_Farbkarte_INT.pdf"}},
      {"analyte":"NO3","kit":"VASTOCEAN","revision":"unverified","sample_ml":5,"reaction_seconds":120,
       "chart_levels":[],"unit":"mg/L NO3","status":"third-party directions; verify kit and powder dosing"},
      {"analyte":"NH3","kit":"Thủy Phước","revision":"unverified","sample_ml":5,"reaction_seconds":600,
       "chart_levels":reference()["chart_levels"],"unit":None,"printed_unit":"mg/L","reference":reference(),
       "status":"photo transcription only; verify chart measurand and instructions; no automatic free ammonia conversion"}]
