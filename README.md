# analog2uvc
A simple way to transform your analog video to digital with the lowest latency possible.

# Steps
## Products needed
 - The main product is the ms2107, a video and audio IC with ADCs integrated in order to transform the analog video and output it as digital via USB 2.0. Luckily aliexpress, have the perfect product for it, without having to make any pcb solder or difficult mounting. Just get this mounted PCB (if not available search for another store): [CVBS To USB Capture AV CVBS (MS2107)](https://a.aliexpress.com/_EyIIVRu). I bougth the usb-c version, but you can select whatever you want, the 3d printed mounting case is compatible with both. Important information if you are using quest headsets: you can try an usb-c splitter in order to separate the data and the charging if you have external battery or strap, something like this (i did not try it myself, so buy it by your own risk, with this model you should purchase the usb-a (normal usb) ms2107 pcb): [USB-C to USB-A(data) and USB-C(power)](https://a.aliexpress.com/_ExuUcmE).
 - The second thing is a 1 x 9 header pin or even 3 jumper cables in order to connect the external FPV diversity module.
 - Short cable or adapter to connect the pcb to the headset or other device, if you have a log cable like my is pretty uncomfortable and the latency could be worse, just get the shortest cable you can.
 - The 3d printed parts are the third thing needed, you can just mount it wherever you want, but if you have a 3d printer or can buy 3d printed pieces
 - Optionally you can search for a slim heatsink that can go in the case and put it on the ms2107, it gets pretty hot when running for a while. You can even make one with a coke can in order to disipate some heat.
